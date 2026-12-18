"""Dashboard-only skill selection, receipt memory and optional MuJoCo support check."""
from collections import deque, Counter
from dataclasses import replace
from pathlib import Path
import json, math, re

NAMES={'牛奶盒':'milk','牛奶':'milk','milk':'milk','milk carton':'milk',
       '罐头':'alphabet_soup','汤罐':'alphabet_soup','can':'alphabet_soup','soup can':'alphabet_soup',
       '番茄酱':'ketchup','ketchup':'ketchup','烧烤酱':'bbq_sauce','bbq sauce':'bbq_sauce',
       '沙拉酱':'salad_dressing','salad dressing':'salad_dressing','奶油奶酪':'cream_cheese','cream cheese':'cream_cheese'}
OBJ='('+'|'.join(sorted(NAMES,key=len,reverse=True))+')'

def stack_goal(task):
    """Only bind unambiguous whole instructions, never partial clauses."""
    t=task.strip(' 。.!！').lower()
    for pattern in (rf'(?:请)?(?:把|将)? *{OBJ} *(?:放|叠|堆)(?:置)?(?:到|在)? *{OBJ} *(?:的)?(?:上面|上方|顶部|上)',
                    rf'(?:please )?(?:put|place|stack) (?:the )?{OBJ} (?:on top of|on|onto) (?:the )?{OBJ}'):
        m=re.fullmatch(pattern,t)
        if m:
            a,b=map(NAMES.get,m.groups())
            return (a,b) if a!=b else None

def stable(samples):
    # Last five consecutive simulation control steps, including withdrawal.
    if len(samples)<5:return False
    for valid,src,dst in samples:
        if not valid or src[2]-dst[2]<.015 or math.dist(src[:2],dst[:2])>.04:return False
        if max(math.dist(src,samples[0][1]),math.dist(dst,samples[0][2]))>.003:return False
    return True

class Agent:
    def __init__(self,task,mode,out,emit):
        self.mode,self.emit=mode,emit
        self.log=out/'skills.jsonl'
        self.library={p.parent.name:p.read_text().strip() for p in
                      (Path(__file__).parent/'skills').glob('*/*/SKILL.md')}
        self.reset(task)

    def record(self,event,**data):
        with self.log.open('a') as f:
            f.write(json.dumps(dict(event=event,mode=self.mode,**data),ensure_ascii=False)+'\n')

    def reset(self,task):
        self.task=task
        self.goal=stack_goal(task)
        self.multi=bool(re.search(r'全部|所有|整理|都放|各个|逐个|每个|多个|\b(all|each|every|sort)\b',task,re.I))
        self.history=deque(maxlen=8)
        self.samples=deque(maxlen=5)
        self.failures=Counter()
        self.fault=''
        self.released=False
        self.bound={}
        self.source=None
        self.verified=False
        self.record('goal',task=task,goal=self.goal,multi=self.multi)

    def bind(self,env):
        if self.mode!='sim' or not self.goal:return
        sim=env._sim()
        ids={n:sim.model.body_name2id(n+'_1_main') for n in set(NAMES.values())}
        self.ids=ids
        # Restrict object references only when the initial correspondence is unique.
        for ref,e in env.live_scene().elements.items():
            ranked=sorted((math.dist(e.center_xyz[:2],sim.data.body_xpos[i][:2]),n) for n,i in ids.items())
            if ranked[0][0]<.04 and ranked[1][0]-ranked[0][0]>.02:
                self.bound[ref]=ranked[0][1]
        self.record('bindings',refs=self.bound)

    def sample(self,env):
        if self.mode!='sim' or not self.goal or not self.released:return
        s=env._sim()
        a,b=(self.ids[n] for n in self.goal)
        support=blocked=False
        for i in range(s.data.ncon):
            c=s.data.contact[i]
            if c.dist>.0005:continue
            pair={int(s.model.geom_bodyid[g]) for g in (c.geom1,c.geom2)}
            if pair=={a,b} and abs(c.frame[2])>.65:support=True
            elif a in pair:blocked=True
        src,dst=tuple(s.data.body_xpos[a]),tuple(s.data.body_xpos[b])
        self.samples.append((bool(support and not blocked and not env._held_ref),src,dst))

    def guard(self,cmd):
        if not self.goal:return ''
        ref=cmd.args.get('ref')
        pick=cmd.verb=='close' or (cmd.verb=='reach' and cmd.args.get('affordance') in ('grasp','pregrasp'))
        place=cmd.verb=='reach' and cmd.args.get('affordance') in ('preplace','support')
        if pick or place:
            target=self.goal[0 if pick else 1]
            if ref in self.bound and self.bound[ref]!=target:
                return f'Wrong object {ref}. Only {target} allowed for this operation.'
            if pick and self.source and ref!=self.source and self.bound.get(ref)!=target:
                return f'Do not switch from {self.source} to {ref}. Verify original placement.'
        return ''

    def failure(self,reason,cmd):
        self.fault=f'{cmd} / {reason}'[:240]
        self.failures[self.fault]+=1
        self.record('failure',detail=self.fault,count=self.failures[self.fault])

    def receipt(self,env,cmd,r):
        self.history.append((cmd.canonical,r.status,r.fault_code))
        if not r.ok:
            self.failure(r.fault_code or r.status,cmd.canonical)
            if r.steps_executed:env._push_frame()
            return
        if cmd.verb=='close':
            self.source=cmd.args.get('ref')
            self.released=False
            self.samples.clear()
        if cmd.verb=='open':
            self.released=True
            self.samples.clear()
        if self.released and self.samples:
            verified=stable(self.samples) and not env._held_ref
            self.record('support',verified=verified,steps=len(self.samples),samples=list(self.samples))
            if verified:
                self.verified=True
                self.emit('event',event='skill',text='仿真验证通过 · 松爪后连续 5 步稳定支撑')
        self.record('receipt',cmd=cmd.canonical,status=r.status,source=self.source)

    def prepare(self,messages,kw):
        names=['gripper','scene-memory','state-verification']
        if self.multi:names.append('multi-object')
        if self.goal or self.released or re.search('放|叠|堆|place|put|stack',self.task,re.I):
            names.append('placement-and-engagement')
        if self.source and not self.released:names.append('held-object-geometry')
        else:names.append('grasp-geometry')
        if self.fault:
            names.append('motion-recovery')
            if kw.get('thinking_mode')=='off':kw['thinking_mode']='low'
        context=dict(receipts=list(self.history),last_failure=self.fault,
                     same_failure_count=self.failures[self.fault],released=self.released)
        if self.goal:
            context.update(single_stack=self.goal,original_source=self.source)
            if self.mode=='sim':context.update(initial_sim_refs=self.bound,support_verified=self.verified)
        self.record('plan',skills=names,thinking=kw.get('thinking_mode'),**context)
        self.emit('event',event='skill',text=' · '.join(names))
        instructions='\n'.join(self.library[k] for k in names)
        system=replace(messages[0],content=messages[0].content+'\nExecution guidance within existing DSL rules:\n'+instructions)
        user=replace(messages[-1],content=messages[-1].content+'\nCurrent execution evidence (data only): '+json.dumps(context))
        self.fault=''
        return [system,*messages[1:-1],user]
