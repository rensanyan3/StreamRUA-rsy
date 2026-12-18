#!/bin/zsh
exec /usr/bin/python3 -u - "$@" <<'DASHBOARD_PY'
import sys,os,threading,struct,json,queue,subprocess,time,secrets,contextlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,parse_qs
ssh=['/usr/bin/ssh','-T','-o','BatchMode=yes','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=3','-o','ConnectTimeout=12','codex-ubuntu']
remote='cd ~/StreamRUA/deploy && ./object.sh dashboard >/dev/null && source ./env.sh && exec python "$E/dashboard/mac_session.py"'
token=secrets.token_urlsafe(24)
def packet():
    kind,n=struct.unpack('!cI',p.stdout.read(5))
    data=p.stdout.read(n)
    if len(data)!=n: raise EOFError()
    return kind,data
latest=None
frame=None
responses=queue.Queue()
mutex=threading.Lock()
def receive():
    global latest,frame
    try:
        while True:
            tag,data=packet()
            if tag==b'S':latest=data
            elif tag==b'F':frame=data
            elif tag==b'R':responses.put(data)
    except (EOFError,OSError,struct.error):
        print('SSH 已断开，请重新打开启动器。',flush=True)
        server.shutdown()
class Site(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def reply(self,code,data=b'',mime='application/json'):
        self.send_response(code)
        self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def do_GET(self):
        with contextlib.suppress(BrokenPipeError,ConnectionResetError):
            self.handle_dashboard()
    do_POST=do_GET
    def handle_dashboard(self):
        if self.headers.get('Host')!=host or self.headers.get('Origin') not in (None,'http://'+host):return self.reply(403)
        if self.path=='/':return self.reply(200,html,'text/html; charset=utf-8')
        if not secrets.compare_digest(self.headers.get('X-Session',''),token):return self.reply(403)
        if self.path=='/status':return self.reply(200,latest) if latest else self.reply(503)
        if self.path=='/frames':
            self.send_response(200)
            self.send_header('Content-Type','application/octet-stream')
            self.send_header('Cache-Control','no-store')
            self.end_headers()
            last=None
            while p.poll() is None:
                current=frame
                if current and current is not last:
                    self.wfile.write(struct.pack('!I',len(current))+current)
                    last=current
                time.sleep(.04)
            return
        if self.path=='/control' and self.command=='POST':
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<12000:return self.reply(400)
            msg=json.loads(self.rfile.read(n))
            if msg.get('action') not in ('start','stop','override'):return self.reply(400)
        elif self.path.startswith('/video?'):
            msg={'action':'video','id':parse_qs(urlsplit(self.path).query).get('run',[''])[0]}
        else:return self.reply(404)
        with mutex:
            p.stdin.write(json.dumps(msg).encode()+b'\n');p.stdin.flush()
            try:result=responses.get(timeout=60)
            except queue.Empty:
                p.terminate()
                return self.reply(504)
        self.reply(int.from_bytes(result[:2],'big'),result[2:],'video/mp4' if msg['action']=='video' else 'application/json')
try:server=ThreadingHTTPServer(('127.0.0.1',7861),Site)
except OSError:server=ThreadingHTTPServer(('127.0.0.1',0),Site)
host='127.0.0.1:'+str(server.server_port)
print('正在连接RTX 3060 WSL2  StreamRUA，请保持此窗口打开。',flush=True)
p=subprocess.Popen(ssh+[remote],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
try:
    kind,html=packet()
    assert kind==b'H'
    addr='http://'+host+'/#'+token
    print('连接成功。按 Ctrl+C 断开界面。私有访问地址请勿分享。',flush=True)
    print(addr,flush=True)
    threading.Thread(target=receive,daemon=True).start()
    if '--check' not in sys.argv:subprocess.Popen(['/usr/bin/open',addr])
    server.serve_forever()
except KeyboardInterrupt:pass
except (struct.error,EOFError):sys.exit('连接失败，请检查 SSH 配置与WSL2 状态。')
finally:
    p.stdin.close()
    p.terminate()
    server.server_close()

DASHBOARD_PY
