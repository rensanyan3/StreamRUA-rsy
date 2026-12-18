"""Limit TCP connect per resolved address without shortening SSE read timeouts."""
import errno
import ipaddress
import os
import socket
import time
import http.client
import urllib.request


class DeepSeekHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, cancel_event=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.cancel_event = cancel_event

    def connect(self):
        # socket.create_connection tries the remaining DNS answers after a TCP
        # failure. Keep the hostname for TLS verification, SNI and the Host header.
        original_timeout = self.timeout
        if self.host != "api.deepseek.com" or not isinstance(original_timeout, (float, int)):
            return super().connect()
        # On mirrored WSL, Mihomo fake-IP addresses may work only on Windows.
        # Route just the official endpoint through local CONNECT in this case.
        # HTTPSConnection still verifies the original hostname, and sends data once.
        if os.getenv("STREAMRUA_PROXY_FALLBACK") == "http://127.0.0.1:7897":
            try:
                addresses = socket.getaddrinfo(self.host, 443, type=socket.SOCK_STREAM)
            except socket.gaierror:
                addresses = []
            fake = (ipaddress.ip_network("198.18.0.0/15"), ipaddress.ip_network("2001:2::/48"))
            if not addresses or any(ipaddress.ip_address(a[4][0]) in net for a in addresses for net in fake):
                self.set_tunnel(self.host, self.port)
                self.host, self.port = "127.0.0.1", 7897
        default_dial = self._create_connection

        def dial(address, timeout, source_address):
            # Retry only the TCP handshake. No TLS/HTTP request has been sent.
            transient = {errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ETIMEDOUT,
                         errno.ECONNREFUSED, errno.ECONNRESET, socket.EAI_AGAIN}
            deadline = time.monotonic() + min(timeout, 7.0)
            for i, cap in enumerate((1.0, 2.0, 3.0)):
                if self.cancel_event is not None and self.cancel_event.is_set():
                    raise InterruptedError("DeepSeek request cancelled")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("DeepSeek connect timeout")
                try:
                    sock = default_dial(address, min(cap, timeout if i == 0 else remaining), source_address)
                    break
                except OSError as exc:
                    if i == 2 or (not isinstance(exc, TimeoutError) and exc.errno not in transient):
                        raise
                    delay = 0.2 * (i + 1)
                    if time.monotonic() + delay >= deadline:
                        raise
                    if self.cancel_event is None:
                        time.sleep(delay)
                    else:
                        self.cancel_event.wait(delay)
            if self.cancel_event is not None and self.cancel_event.is_set():
                sock.close()
                raise InterruptedError("DeepSeek request cancelled")
            # Restore before TLS and before writing any POST data.
            sock.settimeout(original_timeout)
            return sock

        self._create_connection = dial
        try:
            super().connect()
        finally:
            self._create_connection = default_dial


class DeepSeekHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, cancel_event=None):
        super().__init__()
        self.cancel_event = cancel_event

    def https_open(self, req):
        return self.do_open(DeepSeekHTTPSConnection, req, context=self._context, cancel_event=self.cancel_event)
