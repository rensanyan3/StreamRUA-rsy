"""Application session over SSH stdio. Only the four Dashboard operations are exposed."""
import sys,os,json,struct,threading,time,http.client,urllib.parse
from pathlib import Path
base=Path(__file__).parent
session=(Path(os.environ['STREAMRUA_SESSION_DIR'])/'.url').read_text().strip().split('#')[-1]
lock=threading.Lock()
def send(tag,data):
    with lock:
        sys.stdout.buffer.write(struct.pack('!cI',tag,len(data))+data)
        sys.stdout.buffer.flush()
def call(method,path,data=None):
    conn=http.client.HTTPConnection('127.0.0.1',7860,timeout=15)
    conn.request(method,path,body=data,headers={'X-Session':session,'Content-Type':'application/json'})
    return conn,conn.getresponse()
def camera():
    while True:
        conn,r=call('GET','/frames')
        conn.sock and conn.sock.settimeout(None)
        if r.status!=200:os._exit(4)
        try:
            while True:
                n=int.from_bytes(r.read(4),'big')
                if not 0<n<4000000:break
                send(b'F',r.read(n))
        except TimeoutError:pass
        finally:conn.close()
def status():
    while True:
        conn,r=call('GET','/status')
        if r.status!=200:os._exit(4)
        send(b'S',r.read())
        conn.close()
        time.sleep(.24)
def protect(fn):
    try:fn()
    except Exception:os._exit(5)
send(b'H',(base/'index.html').read_bytes())
for fn in (status,camera):threading.Thread(target=protect,args=(fn,),daemon=True).start()
for raw in sys.stdin.buffer:
    msg=json.loads(raw)
    if msg.get('action')=='video':
        conn,r=call('GET','/video?run='+urllib.parse.quote(msg['id'],safe=''))
    else:conn,r=call('POST','/control',raw)
    send(b'R',struct.pack('!H',r.status)+r.read())
    conn.close()
