from pathlib import Path
import os, sys
from streamrua.clock import SessionClock
from streamrua.envs.libero_rt import LiberoRealtimeExecutor
from streamrua.perception.ring import ObservationRing
from streamrua.perception.scene_table import SceneTableManager
from streamrua.providers.inferhub import InferHubStreamProvider
p=InferHubStreamProvider(api_key="offline",model="deepseek-flash")
assert p.url=="https://api.deepseek.com/v1/chat/completions"
for mode in ['off','low','high']:
    d=p.build_payload([],[],128,mode)
    assert d['stream'] and d['thinking']['type']==('disabled' if mode=='off' else 'enabled')
    assert 'chat_template_kwargs' not in d
print('DeepSeek payload OK, no network')
from libero.libero import benchmark
bench=benchmark.get_benchmark_dict()['libero_object']()
for i in range(10):
    states=bench.get_task_init_states(i)
    print(i,bench.get_task(i).language,len(states))
    assert len(states)>=5
ring=ObservationRing()
ex=LiberoRealtimeExecutor(suite='libero_object',task_id=4,init_state_idx=0,seed=7,sam3_url='http://127.0.0.1:8114' if '--sam' in sys.argv else '',clock=SessionClock(),ring=ring,scene_mgr=SceneTableManager(),camera_size=int(os.environ["STREAMRUA_CAMERA_SIZE"]))
try:
    snap=ex.reset()
    Path(os.environ["E"],"task4.png").write_bytes(ring.newest().agentview_png)
    print('scene',str(snap)[:1600])
    print('frame',ring.newest().seq,ex.task_language)
finally: ex.close()
