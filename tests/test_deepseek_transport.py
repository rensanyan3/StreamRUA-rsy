import socket
from unittest.mock import Mock
import pytest
from streamrua.providers.deepseek_transport import DeepSeekHTTPSConnection
from streamrua.providers.inferhub import InferHubStreamProvider, Message

@pytest.mark.parametrize("host,timeout,expected", [
    ("api.deepseek.com",60,1.0),
    ("api.deepseek.com",0.5,0.5),
    ("other.invalid",60,60),
])
def test_separate_tcp_and_tls_timeouts(host,timeout,expected):
    conn=DeepSeekHTTPSConnection(host,timeout=timeout)
    sock=Mock()
    sock.settimeout(timeout)
    dial=Mock(return_value=sock)
    conn._create_connection=dial
    conn._context=Mock()
    conn.connect()
    dial.assert_called_once_with((host,443),expected,None)
    sock.settimeout.assert_called_with(timeout)
    conn._context.wrap_socket.assert_called_once_with(sock,server_hostname=host)
    assert conn._create_connection is dial

@pytest.mark.asyncio
async def test_official_endpoint_unreachable(monkeypatch):
    attempts=[]
    def fail(addr,timeout,source_address):
        attempts.append((addr,timeout))
        raise socket.timeout("no route")
    monkeypatch.setattr(socket,"create_connection",fail)
    p=InferHubStreamProvider(base_url="https://api.deepseek.com/v1",api_key="dummy")
    with pytest.raises(OSError):
        async for _ in p.stream([Message("user","test")]):
            pass
    assert attempts==[(("api.deepseek.com",443),t) for t in (1.0,2.0,3.0)]

def test_unreachable_then_recover():
    import errno
    conn=DeepSeekHTTPSConnection("api.deepseek.com",timeout=60)
    sock=Mock()
    conn._create_connection=Mock(side_effect=[OSError(errno.ENETUNREACH,"test"),sock])
    conn._context=Mock()
    conn.connect()
    assert conn._create_connection.call_count==2
    conn._context.wrap_socket.assert_called_once_with(sock,server_hostname=conn.host)
    sock.settimeout.assert_called_with(60)

def test_cancel_during_dial():
    import threading
    cancel=threading.Event()
    conn=DeepSeekHTTPSConnection("api.deepseek.com",timeout=60,cancel_event=cancel)
    def fail(*args):
        cancel.set()
        raise socket.timeout()
    conn._create_connection=Mock(side_effect=fail)
    with pytest.raises(InterruptedError):conn.connect()
    assert conn._create_connection.call_count==1

def test_tls_error_no_replay():
    conn=DeepSeekHTTPSConnection("api.deepseek.com",timeout=60)
    conn._create_connection=Mock()
    conn._context=Mock()
    conn._context.wrap_socket.side_effect=TimeoutError()
    with pytest.raises(TimeoutError):conn.connect()
    assert conn._create_connection.call_count==1
