import asyncio, httpx,os
os.environ['DASHBOARD_OFFLINE_TEST']='1'
import dashboard as d
async def test():
    h={'X-Session':d.token}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=d.app),base_url='http://127.0.0.1:7860',headers=h) as c:
        for _ in range(65):
            if d.sam_ok():break
            await asyncio.sleep(1)
        assert d.sam_ok()
        d.connected=True
        assert (await c.post('/control',json={'action':'start','prompt':'把牛奶放在篮子里'})).status_code==200
        sent=False
        for _ in range(1400):
            s=(await c.get('/status')).json()
            if s['step']>=3 and not sent:
                r=await c.post('/control',json={'action':'override','id':s['id'],'prompt':'停止原来的任务，抬高夹爪'})
                sent=True
                print('sent',r.status_code,s['step'],flush=True)
            if s['phase']=='finished':break
            await asyncio.sleep(.05)
        print(s,flush=True)
        assert sent and s['task'].startswith('停止') and s['video'] and s['turn']>1
        assert d.jpeg.startswith(b'\xff\xd8')
        assert (await c.get('/video',params={'run':s['id']})).status_code==200
        print('PASSED')
if __name__=='__main__':asyncio.run(test())
