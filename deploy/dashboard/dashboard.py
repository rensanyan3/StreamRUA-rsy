"""StreamRUA live dashboard. Localhost only; connect through SSH."""
import asyncio, contextlib, json, multiprocessing as mp, os, sys, threading, time, signal
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler
import subprocess, secrets
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, Response, StreamingResponse

HOME=Path(__file__).resolve().parent
E=HOME.parent
REPO=Path(os.environ.get('STREAMRUA_REPO', E.parent))
ctx=mp.get_context('spawn')
token=secrets.token_urlsafe(24)
lock=threading.RLock()
state={'phase':'idle','id':'','task':'','pending':'','step':0,'turn':0,'events':[],'lines':'','video':False}
proc=pipe=folder=None
jpeg=b''
serial=0
sam=None
connected=False

def worker(channel,out,task,key,simulate,mode="off",review=False):
    # Only this isolated process imports MuJoCo or substitutes runner classes.
    import runpy,traceback
    os.chdir(REPO)
    sys.path.insert(0,str(REPO/'scripts'))
    os.environ['OPENAI_API_KEY']=key
    os.environ.pop('OPENAI_API_KEY_FILE',None)
    def emit(kind,**data):
        channel.send((kind,data))
    try:
        import numpy as np, cv2
        from dashboard_lib import _short_action_label
        import streamrua.envs.libero_rt as env
        import streamrua.telemetry as telemetry
        import streamrua.providers.inferhub as providers
        from streamrua.providers.base import StreamTiming
        from skill_agent import Agent
        from streamrua.types import ActionReceipt
        agent=Agent(task,mode,out,emit) if mode!='off' else None
        controls={'pending':None,'stop':False,'rev':0}
        def drain():
            while channel.poll():
                msg=channel.recv()
                if msg is None:
                    controls['stop']=True
                else:
                    controls['pending']=(msg,time.monotonic())
                    controls['rev']+=1
        class Log(telemetry.Telemetry):
            def event(self,kind,**fields):
                super().event(kind,**fields)
                if agent and kind in ('safety_denied','evidence_invalidated','line_rejected'):
                    agent.failure(fields.get('reason',kind),fields.get('cmd',''))
                if kind in ('turn_start','turn_done','instruction_override','instruction_override_turn_boundary','safety_denied','evidence_invalidated','midstream_preempt','line_rejected'):
                    emit('event',event=kind,turn=fields.get('turn'),task=fields.get('new_task'),text=fields.get('reason','')[:180])
        class Live(env.LiberoRealtimeExecutor):
            def reset(self,*a,**kw):
                snap=super().reset(*a,**kw)
                if agent:agent.bind(self)
                emit('ready')
                self.preview()
                return snap
            def preview(self):
                obs=self._last_obs
                rgb=np.concatenate([obs[k][::-1] for k in ('agentview_image','robot0_eye_in_hand_image')],axis=1)
                ok,jpg=cv2.imencode('.jpg',rgb[:,:,::-1],[cv2.IMWRITE_JPEG_QUALITY,78])
                if ok:emit('frame',jpg=jpg.tobytes(),step=self._sim_step)
            def _step_env(self,*a,**kw):
                drain()
                if controls['stop']:return False
                keep=super()._step_env(*a,**kw)
                if agent:agent.sample(self)
                self.preview()
                return keep
            def is_done(self):
                drain()
                return controls['stop'] or super().is_done()
            def pop_instruction_override(self):
                drain()
                item=controls['pending']
                if item:
                    controls['pending']=None
                    if agent:
                        agent.reset(item[0])
                        agent.bind(self)
                    return item[0],self.clock.now()-(time.monotonic()-item[1])
                return super().pop_instruction_override()
            async def execute_admitted(self,admitted,**kw):
                cmd=admitted.cmd.canonical
                rev=controls['rev']
                if agent:
                    why=agent.guard(admitted.cmd)
                    if why:
                        agent.failure(why,cmd)
                        emit('event',event='skill',text='目标保护 · '+why)
                        return ActionReceipt(False,'denied',fault_code='goal_mismatch',detail=why,held_ref=self._held_ref)
                label,color=_short_action_label(cmd)
                emit('event',event='motion',text=cmd,label=label,color='#%02x%02x%02x'%color)
                try:
                    r=await super().execute_admitted(admitted,**kw)
                    drain()
                    if agent and rev==controls['rev'] and not controls['pending'] and not controls['stop'] and not kw['cancel_ev'].is_set():
                        agent.receipt(self,admitted.cmd,r)
                        if agent.verified:self._success=True
                    return r
                finally:
                    emit('event',event='motion_end')
        class Stream(providers.InferHubStreamProvider):
            async def stream(self,messages,**kw):
                drain()
                revision=controls['rev']
                if controls['stop']:return
                emit('event',event='sse')
                try:
                    if agent:messages=agent.prepare(messages,kw)
                    if simulate:
                        self.timing=StreamTiming(request_start=time.monotonic())
                        await asyncio.sleep(.25)
                        if revision:
                            yield 'lift 0.06 slow\n'
                            yield 'done "diagnostic"\n'
                        else:
                            yield 'move 0.05 0.12 0.22 slow\n'
                            await asyncio.sleep(2)
                            yield 'done "diagnostic"\n'
                        return
                    # Do not block the new plan on an old HTTP response.
                    source=super().stream(messages,**kw)
                    pending=None
                    try:
                        while True:
                            pending=asyncio.create_task(source.__anext__())
                            while not pending.done():
                                await asyncio.wait([pending],timeout=.04)
                                drain()
                                if controls['stop'] or controls['rev']!=revision:
                                    return
                            drain()
                            if controls['stop'] or controls['rev']!=revision:
                                return
                            try: chunk=pending.result()
                            except StopAsyncIteration:break
                            emit('chunk',text=chunk)
                            yield chunk
                    finally:
                        if pending and not pending.done():pending.cancel()
                        if pending:await asyncio.gather(pending,return_exceptions=True)
                        await source.aclose()
                finally:
                    emit('event',event='sse_end')
        # Use the original watcher for epoch cancellation, the new task and replan.
        if agent and mode=='sim':
            import streamrua.runtime.brain as runtime
            class CheckedBrain(runtime.StreamRUABrain):
                async def _dispatch_one(self,cmd,timing,plan_snapshot,prelim_task,epoch,epoch_cancel):
                    if (cmd.verb=='done' and agent.goal and not agent.verified
                            and not epoch_cancel.is_set() and epoch==self.epoch):
                        prelim_task.cancel()
                        why='Stack not verified. Withdraw vertically if released, then inspect support. Never switch objects.'
                        agent.failure(why,'done')
                        self.feedback.append(why)
                        self._had_fault_prev_turn=True
                        self._log('unverified_done',epoch=epoch,reason=why)
                        epoch_cancel.set()
                        return False
                    return await super()._dispatch_one(cmd,timing,plan_snapshot,prelim_task,epoch,epoch_cancel)
            runtime.StreamRUABrain=CheckedBrain
        if review:
            import streamrua.runtime.brain as runtime
            from goal_check import with_check
            if simulate:
                class FakeReview:
                    async def chat_once(self,messages,**kw):
                        return '{"verdict":"COMPLETE","reason":"离线测试结果"}'
                client=FakeReview()
            else:
                client=providers.InferHubStreamProvider(model='deepseek-flash',
                    base_url='https://api.deepseek.com/v1',api_key=key,timeout_s=10)
            runtime.StreamRUABrain=with_check(runtime.StreamRUABrain,client,controls,drain,emit,
                                            lambda:mode=='sim' and agent.goal)
        env.LiberoRealtimeExecutor=Live
        telemetry.Telemetry=Log
        providers.InferHubStreamProvider=Stream
        sys.argv=['run_libero_eval.py','--custom','--prompt',task,'--save-video','--output-dir',str(out),
          '--api-url','https://api.deepseek.com/v1','--model','deepseek-flash','--wire-api','chat',
          '--camera-size','512','--dispatch-mode','stream_evidence','--thinking-policy','adaptive',
          '--seed','7','--max-turns','20','--max-seconds','180','--sam3-url','http://127.0.0.1:8114']
        runpy.run_path(str(REPO/'scripts/run_libero_eval.py'),run_name='__main__')
        result=json.loads((out/'summary.json').read_text())
        result['visual_review']=review
        result['skill_mode']=mode
        result['support_verified']=bool(agent and agent.verified)
        (out/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
        emit('result',reason='stopped' if controls['stop'] else result['status'],error=(result.get('error') or '').replace(key,'***')[:240])
    except BaseException as exc:
        text=traceback.format_exc().replace(key,'***')
        (out/'dashboard-error.log').write_text(text)
        emit('result',reason='error',error=str(exc).replace(key,'***')[:200])
    finally:
        channel.close()

def collect(p,c,run):
    global jpeg,serial
    try:
        while True:
            kind,d=c.recv()
            with lock:
                if kind=='frame':
                    jpeg=d['jpg'];serial+=1;state['step']=d['step']
                elif kind=='ready':
                    if state['phase']=='starting':state['phase']='running'
                elif kind=='chunk':state['lines']=(state['lines']+d['text'])[-900:]
                elif kind=='event':
                    if d['event']=='review':state['review_note']=d['text']
                    if d['event']=='skill':state['skill_note']=d['text']
                    if d.get('turn'):state['turn']=d['turn']
                    if d['event']=='sse':state['lines']=''
                    if d.get('task'):
                        state['task']=d['task'];state['review_note']=''
                        if state['pending']==d['task']:state['pending']=''
                    d['t']=round(time.monotonic()-state['begin'],3)
                    state['events'].append(d)  # Keep the entire current episode for timeline review.
                elif kind=='result':state.update(d)
    except (EOFError,OSError):pass
    finally:
        c.close();p.join()
        with lock:
            state.update(phase='finished',end=time.monotonic(),video=(run/'rollout.mp4').is_file(),pending='')
            if not state.get('reason'):state['reason']='stopped' if state.get('stop') else 'error'

def sam_ok():
    try:
        with build_opener(ProxyHandler({})).open('http://127.0.0.1:8114/health',timeout=1) as r:
            return json.load(r).get('ready',False)
    except Exception:return False

async def watch_sam():
    global connected,sam
    if not await asyncio.to_thread(sam_ok):
        with (E/'dashboard-sam.log').open('a') as log:
            sam=subprocess.Popen([sys.executable,str(E/'sam_server.py')],stdout=log,stderr=log,env={k:v for k,v in os.environ.items() if 'KEY' not in k})
    while True:
        connected=await asyncio.to_thread(sam_ok)
        await asyncio.sleep(4)

@contextlib.asynccontextmanager
async def lifespan(app):
    watcher=asyncio.create_task(watch_sam())
    (Path(os.environ['STREAMRUA_SESSION_DIR'])/'.url').write_text('http://127.0.0.1:7860/#'+token+'\n')
    try:yield
    finally:
        watcher.cancel()
        if proc and proc.is_alive():
            with contextlib.suppress(Exception):pipe.send(None)
            await asyncio.to_thread(proc.join,5)
            if proc.is_alive():proc.terminate()
        if sam and sam.poll() is None:sam.terminate()

app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
@app.middleware('http')
async def protect(req:Request,next_call):
    host=req.headers.get('host','')
    if host.split(':')[0] not in ('localhost','127.0.0.1'):return Response(status_code=403)
    if req.headers.get('origin') not in (None,'http://'+host):return Response(status_code=403)
    if req.url.path!='/' and not secrets.compare_digest(req.headers.get('x-session',''),token):
        return Response(status_code=403)
    r=await next_call(req)
    r.headers.update({'Cache-Control':'no-store','X-Frame-Options':'DENY','Referrer-Policy':'no-referrer'})
    return r

@app.get('/')
def index():return FileResponse(HOME/'index.html')

@app.get('/status')
def status():
    with lock:
        s=state.copy()
        s['events']=state['events'].copy()
        s['elapsed']=round(s.get('end',time.monotonic())-s['begin'],2) if 'begin' in s else 0
        s['review_supported']=True
        s['skill_version']=1
        s['host']='WSL2 RTX 3060'
        s['sam']=connected
        s['has_key']=bool(os.environ.get('DEEPSEEK_API_KEY'))
        return s

@app.get('/frames')
async def frames():
    async def stream():
        last=-1
        while True:
            if jpeg and last!=serial:
                last=serial
                yield len(jpeg).to_bytes(4,'big')+jpeg
            await asyncio.sleep(.05)
    return StreamingResponse(stream(),media_type='application/octet-stream')

@app.get('/video')
def video(run:str):
    with lock:
        if not state['video'] or run!=state['id']:raise HTTPException(404)
        return FileResponse(folder/'rollout.mp4',filename=run+'.mp4')

@app.post('/control')
async def control(req:Request):
    global proc,pipe,jpeg,folder
    d=await req.json()
    action=d.get('action')
    task=str(d.get('prompt','')).strip()
    if action!='stop' and not 0<len(task)<=1500:raise HTTPException(400,'请输入 1 至 1500 个字符')
    with lock:
        if action=='start':
            if state['phase'] not in ('idle','finished'):raise HTTPException(409,'已有任务正在运行')
            if not connected:raise HTTPException(409,'SAM3 尚未就绪')
            key=str(d.get('key','')).strip() or os.environ.get('DEEPSEEK_API_KEY','')
            mode=d.get('mode','off')
            if mode not in ('off','skills','sim'):raise HTTPException(400,'未知技能模式')
            review=d.get('review') is True
            simulate=os.environ.get('DASHBOARD_OFFLINE_TEST')=='1'
            if not key and not simulate:raise HTTPException(400,'请填写 DeepSeek API Key')
            name=time.strftime('%Y%m%d_%H%M%S')+'_dashboard_'+secrets.token_hex(3)
            folder=E/('diagnosis' if simulate else 'results')/name
            folder.mkdir(parents=True)
            pipe,child=ctx.Pipe()
            proc=ctx.Process(target=worker,args=(child,folder,task,key or 'offline',simulate,mode,review))
            proc.start();child.close()
            jpeg=b''
            state.clear()
            state.update(phase='starting',review=review,mode=mode,id=name,task=task,pending='',step=0,turn=0,events=[],lines='',begin=time.monotonic(),video=False)
            threading.Thread(target=collect,args=(proc,pipe,folder),daemon=True).start()
        elif action in ('override','stop'):
            if d.get('id')!=state['id'] or state['phase'] not in ('starting','running') or state.get('reason'):
                raise HTTPException(409,'任务已结束，请刷新状态')
            if action=='override':
                pipe.send(task);state['pending']=task
            else:
                pipe.send(None);state.update(phase='stopping',stop=True)
        else:raise HTTPException(400)
    return {'ok':True}

if __name__=='__main__':
    import uvicorn
    os.umask(0o077)
    uvicorn.run(app,host='127.0.0.1',port=7860,access_log=False)
