"""JoyTwin Minecraft 适配器。每个角色一个桥接器所有者，规划线程和推理线程不接触输入。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from contextvars import copy_context
from pathlib import Path
import math
import os
import secrets
import tempfile
import threading
import time

from joy_pipeline import Action, Frame, JoyPipeline, Plan
import mc_trace as timing


def seconds(name, default):
    value=float(os.getenv('AUTOPLAY_JOY_MC_'+name, default))
    if not math.isfinite(value) or not 0 < value <= 120:
        raise ValueError(name)
    return value


def valid_packet(action):
    """Validate the native MC packet without applying browser-only key policies."""
    if not isinstance(action,dict):
        return False
    mouse=action.get('mouse',{})
    parts=action.get('keys_33ms',[])
    if not isinstance(mouse,dict) or not isinstance(parts,list) or len(parts)>6:
        return False
    for field,limit in [('dx',10000),('dy',10000),('wheel',120)]:
        v=mouse.get(field,0)
        if type(v) is not int or abs(v)>limit:
            return False
    return all(isinstance(part,list) and all(isinstance(key,str) and key
               and key.isascii() for key in part) for part in parts)


def has_input(action):
    return any(action.get('keys_33ms',[])) or any(
        action.get('mouse',{}).get(k) for k in ('dx','dy','wheel'))


def motion_only(action):
    """Only overlap a sustained locomotion packet. Other inputs still run normally."""
    if not valid_packet(action):
        return False
    mouse = action.get('mouse') or {}
    parts = action.get('keys_33ms')
    return bool(not any(mouse.get(a) for a in ('dx','dy','wheel'))
                and isinstance(parts,list) and len(parts)==6
                and sum(any(key.lower() in ('w','a','s','d') for key in part) for part in parts)>=2
                and all(all(key.lower() in ('w','a','s','d','shift','space','ctrl',
                      'lshift','rshift','lctrl','rctrl') for key in part) for part in parts))


def playable(state):
    return (state.get('gameMode')=='survival' and type(state.get('life')) is int
            and state.get('joyScreen') and 'activeWindow' in state
            and state['activeWindow'] is None and (state.get('health') or 0)>0)


def scope(state):
    return state.get('life'), state.get('joyScreen')


def changed_bag(a,b):
    return any(a.get(k)!=b.get(k) for k in ('inventory','selected','hotbarIndex','playerSlots'))


def delegate():
    return dict(task='play', delegated=True, provisional=True, text='结合现场与任务自主行动')


class Actor:
    """All bot calls are synchronous on this actor. Only one action may be outstanding."""
    def __init__(self, team, bot, slot, task, folder, steps, previous, trail, scope_id, stop, progress,
                 *,single=True):
        self.t, self.bot, self.k, self.task = team,bot,slot,task
        self.folder, self.steps, self.stop, self.progress = Path(folder),steps,stop,progress
        self.history, self.trail, self.scope_id = list(previous), list(trail), scope_id
        self.samples=team.strategy55.recent_samples(scope_id,[slot])
        self.reader=team.qwen.BackgroundGuide(team.mc_guide.live_guide)
        self.seq=self.total=self.stalls=self.horizon=0
        self.origin=self.after=self.next_frame=self.warm=self.future=self.fatal=None
        self.counts={}
        self.collected={}
        self.completed=[]
        self.last_scope=None
        self.mission=team.strategy55.objective()
        bot.joy_cancelled=lambda: stop.is_set() or team.strategy55.objective()!=self.mission
        self.frame_ttl=seconds('FRAME_TTL',3.)
        self.plan_ttl=seconds('PLAN_TTL',30.)
        self.prefetch=os.getenv('AUTOPLAY_JOY_MC_PREFETCH','1')=='1'
        self.prefetch_delay=float(os.getenv('AUTOPLAY_JOY_MC_PREFETCH_DELAY','.055'))
        if not 0<=self.prefetch_delay<=.15:
            raise ValueError('PREFETCH_DELAY')
        self.single=single
        self.variant='joy' if self.prefetch else 'joy-no-prefetch'
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='joy-predict-'+slot)
        self.pipe=JoyPipeline(task,slot,{},plan=self.plan,decide=self.decide,
            apply=self.apply,release=self.release,frame_ttl=self.frame_ttl,
            plan_ttl=self.plan_ttl,plan_interval=seconds('PLAN_INTERVAL',6.))

    def capture(self):
        self.seq+=1
        start=timing.now()
        # Two files suffice. A planner receives its own immutable image bytes.
        path=self.folder/f'{self.k}-{self.seq%2}.png'
        path.unlink(missing_ok=True)
        view=self.bot.render_view(path)
        stamp=dict(event='step',role=self.k,variant=self.variant,capture=start,frame=timing.now(),seq=self.seq)
        if view.get('mode')!='offscreen' or not path.is_file() or not view.get('state'):
            raise RuntimeError('JoyTwin 需要可复核的离屏图像及同一角色状态')
        self.t.publish_view(self.k,view)
        return view,stamp

    def snapshot(self):
        if self.next_frame is not None and (self.pipe.stats()['ready'] or
                self.pipe.version!=self.next_frame[1].get('prefetchVersion')):
            self.next_frame=self.warm=None
        view,stamp=self.capture() if self.next_frame is None else self.next_frame
        self.next_frame=None
        state=view['state']
        self.row=stamp
        self.row.update(step=self.step,status='stale')
        self.role=dict(task='wait',text='复核状态')
        self.count=0
        self.reply=self.response=self.native=None
        self.after=None
        self.recheck=None
        self.before=state
        self.selection=state
        self.origin=self.origin or state.get('pos')
        risk=self.t.emergency_roles({self.k:state},self.t.strategy55.decision_baseline(
            self.history[-1] if self.history else {}))
        self.urgent=(risk or {}).get(self.k)
        identity=(*scope(state),bool(self.urgent))
        if self.last_scope is not None and identity!=self.last_scope:
            self.pipe.set_goal({})
            self.warm=None
            self.stalls=0
        self.last_scope=identity
        data=dict(obs=view,image=Path(view['path']).read_bytes(),previous=tuple(self.history),
                  trail=tuple(self.trail),samples=tuple(self.samples),mission=self.mission)
        return Frame(self.task,self.k,self.seq,state.get('life'),state.get('joyScreen'),
                     data,at=stamp['capture']/1000,urgent=bool(self.urgent),
                     version=stamp.get('prefetchVersion'))

    def plan(self, view):
        import retrieve56
        t,k=self.t,self.k
        f=view.frame
        d=f.data
        start=timing.now()
        status='error'
        try:
            if self.stop.is_set() or view.cancelled() or not playable(d['obs']['state']):
                status='stale'
                return None
            t.team_runtime.check_memory()
            state=d['obs']['state']
            guide=t.mc_guide.guide_snapshot(self.reader,state)
            library=retrieve56.library({k:state},d['previous'],d['mission'])
            if self.stop.is_set() or view.cancelled():
                status='stale'
                return None
            with tempfile.TemporaryDirectory(prefix='joy-mc-plan-') as tmp:
                path=Path(tmp)/'snapshot.png'
                path.write_bytes(d['image'])
                frame=dict(d['obs'],path=str(path))
                role=t.plan({k:frame},list(d['previous']),list(d['trail']),guide,
                            knowledge=library,samples=d['samples'])[k]
            if self.stop.is_set() or view.cancelled() or t.strategy55.objective()!=d['mission']:
                status='stale'
                return None
            status='returned'
            return Plan(dict(role=role,state=state,at=f.at,seq=f.seq,mission=d['mission'],
                             duration=(timing.now()-start)/1000),phase='qwen')
        except t.team_runtime.ResourceBusy as exc:
            self.fatal=exc
            self.stop.set()
            raise
        finally:
            timing.emit(dict(event='plan',variant=self.variant,role=k,seq=f.seq,version=view.version,
                             status=status,planMs=round(timing.now()-start,3)))

    def release(self, reason):
        self.bot.joy_release()

    def predict(self, obs, role, previous, stamp):
        self.t.team_runtime.check_memory()
        stamp['infer']=timing.now()
        try:
            if role.get('provisional'):
                goal=self.mission[:160] or '结合当前地形和物资推进生存任务'
                prompt=f'{goal}。根据新画面自主决定当前一步，优先保命。若没有合适的操作就等待。'
                return self.t.team_vision.infer_step(self.k,obs['path'],prompt)
            if self.single and (role.get('route') or {}).get('direction') in self.t.DIRECTION_KEYS:
                visual=self.t.visual_walk(obs,role)
                if visual:
                    return visual
            return self.t.predict_step(self.k,obs,role,previous)
        finally:
            stamp['decision']=timing.now()

    def stale(self, view):
        return (view.cancelled() or self.stop.is_set() or view.frame.task!=self.task
                or view.frame.role!=self.k or view.frame.seq!=self.row['seq']
                or self.pipe.version!=view.version or self.t.strategy55.objective()!=self.mission)

    def decide(self, view):
        f=view.frame
        if self.stale(view) or not playable(self.before):
            return None
        self.row.update(version=view.version,urgent=f.urgent)
        self.role=self.urgent or view.goal.get('role') or delegate()
        if self.warm and self.warm[:3]!=(f.seq,view.version,self.role):
            self.warm=None
            for key in ('infer','decision'):
                self.row.pop(key,None)
            self.recheck='stale_prefetch'
            return None
        if view.goal and not self.urgent:
            source=view.goal['state']
            self.selection=source
            self.row['planSeq']=view.goal['seq']
            self.row['planSeconds']=view.goal['duration']
            if (scope(source)!=scope(self.before) or time.monotonic()-view.goal['at']>self.plan_ttl
                    or view.goal['mission']!=self.mission or changed_bag(source,self.before)):
                self.recheck='stale_plan'
                return None
            self.row['planAgeMs']=round((time.monotonic()-view.goal['at'])*1000,3)
        if getattr(self,'last_version',None)!=view.version:
            self.horizon=self.stalls=0
            self.last_version=view.version
        self.horizon+=1
        if self.role.get('task')=='wait':
            self.row.update(status='wait',decision=timing.now())
            self.recheck='wait'
            return None
        if self.t.native_option(self.role):
            self.row.update(decision=timing.now(),interaction=True)
            return Action(None)
        if self.warm and self.warm[:3]==(f.seq,view.version,self.role):
            self.response=self.warm[3]
            self.row['prefetchUsed']=True
        else:
            self.row['prefetchUsed']=False
            self.response=self.predict(f.data['obs'],self.role,self.history,self.row)
        self.warm=None
        self.t.team_runtime.check_memory()
        if self.stale(view):
            return None
        action=(self.response or {}).get('action')
        if not valid_packet(action) or self.response.get('parseError') or self.response.get('rejected'):
            self.row['status']='invalid'
            self.recheck='invalid'
            return None
        if self.t.team_vision.confirmed_idle(self.response):
            self.row['status']='idle'
            return None
        if not has_input(action):
            self.row['status']='invalid'
            self.recheck='invalid'
            return None
        return Action(action)

    def overlap(self, view, action):
        # Speculate only while a genuine sustained move is being executed.
        if (not self.prefetch or self.step>=self.steps or not motion_only(action)
                or not (self.role.get('delegated') or self.urgent)
                or self.pipe.stats()['ready'] or self.stale(view)):
            return
        # Give the first movement a physics tick before rendering. The bridge
        # continues the original 33 ms slices while this owner thread waits.
        if self.stop.wait(self.prefetch_delay) or self.stale(view):
            return
        obs, stamp=self.capture()
        self.row.update(nextCapture=stamp['capture'],nextFrame=stamp['frame'])
        state=obs['state']
        if obs.get('joyInvalid') or not playable(state) or scope(state)!=scope(self.before) or self.stale(view):
            return
        if self.pipe.stats()['ready'] or self.stop.is_set():
            return
        self.next_frame=obs,stamp
        ctx=copy_context()
        self.future=self.pool.submit(ctx.run,self.predict,obs,self.role,tuple(self.history),stamp)

    def apply(self, view, item):
        self.t.team_runtime.check_memory()
        quick=(os.getenv('AUTOPLAY_JOY_MC_LIGHT')=='1' and not self.t.native_option(self.role)
               and not (self.role.get('route') or {}).get('direction'))
        at=timing.now()
        latest=self.bot._request({'type':'state','guardOnly':quick},timeout=4)['data']
        self.row['guardMs']=round(timing.now()-at,3)
        self.row['lightGuard']=quick
        previous=dict(health={self.k:self.before.get('health')},safety={self.k:self.before.get('safety')})
        route=self.role.get('route') or {}
        if (self.stale(view) or not playable(latest) or scope(latest)!=scope(self.before)
                or changed_bag(self.before,latest)
                or (not self.urgent and self.t.new_emergency({self.k:latest},previous))
                or (self.urgent and not self.t.emergency_roles({self.k:latest},previous))
                or (route.get('direction') and not self.t.same_walk(self.before,latest))):
            self.recheck='stale'
            return
        ttl=self.frame_ttl-(time.monotonic()-view.frame.at)
        guard=dict(task=self.task,role=self.k,version=view.version,seq=view.frame.seq,
                   life=view.frame.life,screen=view.frame.screen,expires=int((time.time()+ttl)*1000))
        if ttl<=0 or self.stale(view):
            self.recheck='stale'
            return
        # A prefetched observation may predate the end of the last packet.
        # Measure displacement against the final preflight snapshot only.
        self.before=dict(self.before,**latest) if quick else latest
        self.row['dispatch']=timing.now()
        if self.t.native_option(self.role):
            # Keep the original offer and its identity. Never transfer its index
            # to the new inventory or generated offer list.
            self.bot.joy_guard=guard
            self.bot.joy_check=lambda: not self.stale(view)
            try:
                if route['kind']=='secure':
                    if self.t.supply_value(latest)<14:
                        self.recheck='stale'
                        return
                    reply=self.bot._request({'type':'secure'},timeout=25)
                    skip=(reply.get('data') or {}).get('skip')
                    if skip:
                        reply=dict(reply,ok=False,detail=skip)
                else:
                    reply=self.t.verified_interaction(self.bot,view.goal['state'],self.role)
                self.count=int(bool(reply and reply.get('ok')))
                self.native=dict(kind=route['kind'],name=route['name'],ok=bool(self.count),
                                 detail=reply.get('detail') if reply else '目标已变化')
            finally:
                self.bot.joy_guard=self.bot.joy_check=None
        else:
            action=item.payload
            continuous=bool(self.urgent or self.role.get('delegated'))
            announce=continuous and self.prefetch and self.step<self.steps and motion_only(action)
            try:
                if self.bot.joy_begin(dict(action,urgent=continuous),guard,continuous,announce):
                    self.overlap(view,action)
                self.reply=self.bot.joy_end()
                self.row['ack']=timing.now()
                self.count=int(not self.reply.get('idle',True))
            finally:
                if self.reply is None:
                    self.release('ack')
        if 'ack' not in self.row:
            self.row['ack']=timing.now()
        self.row['status']=timing.outcome(self.t,self.response,self.count,self.reply,self.role)
        if (self.reply or {}).get('detail')=='stale':
            self.row['status']='stale'
        if self.count and route.get('direction') and not self.urgent:
            # Preserve the baseline settling window for ordinary verified steps.
            for _ in range(4):
                if self.stop.wait(.06):
                    break
                state=self.bot._request({'type':'risk'},timeout=1)['data']
                if scope(state)[0]!=view.frame.life or not state.get('health'):
                    break
            self.next_frame=None

    def complete_prefetch(self, version):
        if self.future is None:
            return
        future,self.future=self.future,None
        obs,stamp=self.next_frame
        result=future.result()
        self.row.update(nextInfer=stamp['infer'],nextDecision=stamp['decision'])
        after=self.after
        previous=dict(health={self.k:obs['state'].get('health')},safety={self.k:obs['state'].get('safety')})
        if (self.stop.is_set() or self.recheck or not self.count or not playable(after)
                or scope(obs['state'])!=scope(after) or changed_bag(obs['state'],after)
                or self.t.new_emergency({self.k:after},previous)
                or not motion_only((result or {}).get('action'))
                or self.pipe.stats()['ready'] or self.pipe.version!=version
                or time.monotonic()-stamp['capture']/1000>=self.frame_ttl):
            self.row['prefetchDiscarded']=True
            self.next_frame=None
            return
        self.warm=(stamp['seq'],version,self.role,result)
        stamp['prefetchVersion']=version

    def feedback(self):
        # A capture made during the packet is not the acknowledgement or proof of progress.
        try:
            self.after=self.bot._request({'type':'state'},timeout=5)['data']
        finally:
            if (self.reply or {}).get('held'):
                self.release('feedback')
        if self.t.settling_step(self.before.get('pos'),self.after,self.role,self.count):
            self.stop.wait(.16)
            self.after=self.bot._request({'type':'state'},timeout=5)['data']
        self.row.update(feedback=timing.now(),feedbackKind='state')
        if hasattr(self.bot,'_note_state'):
            self.bot._note_state(self.after)
        a,b=self.before,self.after
        moved=self.t.displacement(a.get('pos'),b.get('pos'))
        if scope(a)!=scope(b) or not playable(b):
            self.recheck='scope'
        elif self.row['status'] in ('invalid','error','stale','rejected'):
            self.recheck=self.recheck or self.row['status']
        elif self.t.native_option(self.role):
            self.recheck=self.verify_native(a,b)
        elif self.role.get('task')=='play':
            if self.count and moved is not None and moved<.05 and motion_only(self.response['action']):
                self.stalls+=1
            else:
                self.stalls=0
            if self.stalls>=2:
                self.recheck='blocked'
            elif changed_bag(a,b):
                self.recheck='inventory'
            elif not self.urgent and not self.role.get('provisional'):
                more=self.t.strategy55.more_views(self.role,self.horizon,self.count,self.reply,a.get('life'),b.get('life'))
                if more is None:
                    more=self.t.strategy54.continuing_intent(self.role,self.count,self.reply,a.get('life'),b.get('life'))
                if not more:
                    self.recheck='horizon'
        self.row.update(verify=self.recheck or 'continue',moved=moved,lifeChanged=a.get('life')!=b.get('life'))
        self.total+=self.count
        self.complete_prefetch(self.row.get('version'))
        if self.recheck:
            self.next_frame=self.warm=None
            if self.recheck=='wait':
                if self.horizon==1:
                    self.pipe.wake('wait')
            elif self.row.get('version') is not None and self.row.get('planSeq') is not None:
                self.pipe.set_goal({})
            elif self.recheck in ('blocked','scope') and not (
                    self.pipe.stats()['planning'] or self.pipe.stats()['ready']):
                self.pipe.wake(self.recheck)
            self.stalls=0

    def verify_native(self,a,b):
        if not self.count:
            return 'blocked'
        kind,name=self.native['kind'],self.native['name']
        delta=self.t.inventory_delta(a.get('inventory'),b.get('inventory'))
        if kind=='discard':
            option=self.selection['options'][self.role['route']['index']]
            confirmed=delta.get(name,0)==-option['amount']
        elif kind=='craft':
            confirmed=delta.get(name,0)>0
        elif kind in ('eat','place','wear'):
            confirmed=delta.get(name,0)<0
        elif kind=='equip':
            confirmed=b.get('selected')==name
        elif kind=='gather':
            return 'pickup' if any(n>0 for n in delta.values()) else 'unconfirmed'
        else:
            return 'receipt'
        return 'completed' if confirmed else 'unconfirmed'

    def record(self):
        t,k=self.t,self.k
        a,b=self.before,self.after
        result={}
        if a.get('life')!=b.get('life'):
            result=dict(status='respawned',delta=None,inventoryUnchanged=(
                t.stock_counts(a)==t.stock_counts(b) if a.get('inventory') is not None
                and b.get('inventory') is not None else None))
            self.trail=[]
            self.origin=b.get('pos')
        elif self.native or a.get('inventory')!=b.get('inventory'):
            delta=t.inventory_delta(a['inventory'],b['inventory']) if (
                a.get('inventory') is not None and b.get('inventory') is not None) else None
            status=t.craft_receipt(self.native,delta)
            result=dict(status=status,delta=delta)
            if status and status.get('kind')=='gather' and not status.get('ok') and (delta or {}).get(status['name'],0)>0:
                result['observedPickup']={status['name']:delta[status['name']]}
            if status and status.get('ok'):
                kind,name=status['kind'],status['name']
                if kind=='gather' and delta:
                    result['gained']={item:n for item,n in delta.items() if n>0}
                    for item,n in result['gained'].items():
                        self.collected[item]=self.collected.get(item,0)+n
                if ((kind=='craft' and (delta or {}).get(name,0)>0)
                    or (kind in ('eat','discard','wear','place') and (delta or {}).get(name,0)<0)
                    or (kind=='equip' and b.get('selected')==name)):
                    self.completed.append(dict(kind=kind,name=name))
        self.result=result
        event=dict(roles={k:self.role}, inputs={k:self.count}, start={k:a.get('pos')},
                   end={k:b.get('pos')}, heading={k:a.get('yaw')}, health={k:b.get('health')},
                   food={k:b.get('food')}, safety={k:b.get('safety')},
                   inventory={k:b.get('inventory')}, gear={k:b.get('gear')},
                   observedRisk={k:{field:a.get(field) for field in ('health','food','safety')}},
                   pathChecks={k:t.strategy54.approach_info(a)},
                   resourceSurvey={k:a.get('resourceSurvey')},
                   inventoryFree={k:(a.get('capacity') or {}).get('free')},
                   chosenResource={k:t.strategy55.selected_offer(self.role,self.selection)},
                   packets={k:t.team_vision.packet((self.response or {}).get('action'))},
                   results={k:result} if result else {})
        sample=t.strategy55.sample(dict(event,time=time.time()),k)
        if sample:
            self.samples.append(sample)
        self.history=(self.history+[event])[-3:]
        self.trail=(self.trail+[event['end']])[-80:]
        t.team_vision.log(dict(game='minecraft',scope=self.scope_id,strategyVersion='joy-mc',
            actorSource='survival' if self.native else 'visual38' if (self.response or {}).get('policy')=='visual38'
                        else 'lumine2' if self.response else 'wait',
            plannerSeconds=self.row.get('planSeconds'),urgent={k:self.role['text']} if self.urgent else {},
            activeWindow={k:a.get('activeWindow')},ground={k:a.get('ground')},
            decoding={k:(self.response or {}).get('inferSec')},
            preInventory={k:t.stock_counts(a)}, joy=dict(self.row),**event))

    def run(self):
        try:
            for self.step in range(1,self.steps+1):
                if self.stop.is_set():
                    break
                self.t.team_runtime.check_memory()
                if self.t.strategy55.objective()!=self.mission:
                    self.stop.set()
                    raise RuntimeError('mission changed')
                self.progress(self.k,self.step,self.total)
                frame=self.snapshot()
                if frame.data['obs'].get('joyInvalid'):
                    self.release('capture_scope')
                    self.recheck='capture_scope'
                    self.next_frame=self.warm=None
                elif playable(self.before):
                    if not self.pipe.tick(frame):
                        self.release('expired')
                    if self.pipe.stats()['release_failed']:
                        raise RuntimeError('release failed')
                    if self.fatal:
                        raise self.fatal
                    if self.pipe.stats().get('errors',0)>getattr(self,'seen_errors',0):
                        self.seen_errors=self.pipe.stats()['errors']
                        self.row['error']=self.pipe.stats()['last_error']
                        if self.row['error'].endswith('/ResourceBusy'):
                            raise self.t.team_runtime.ResourceBusy('资源等待 · 角色推理内存不足')
                        if not self.row['error'].startswith('plan/'):
                            self.row['status']='error'
                else:
                    self.release('unplayable')
                    self.row['status']='rejected'
                self.feedback()
                if type((self.response or {}).get('inferSec')) in (int,float):
                    self.row['modelMs']=round(self.response['inferSec']*1000,3)
                timing.finish(self.row,self.reply)
                self.record()
                status=self.row['status']
                self.counts[status]=self.counts.get(status,0)+1
                if status=='wait':
                    self.stop.wait(.2)
            if self.fatal:
                raise self.fatal
            if not self.after:
                raise RuntimeError('job cancelled')
            return self
        except BaseException:
            self.stop.set()
            raise
        finally:
            try:
                self.pipe.cancel()
                self.release('shutdown')
            finally:
                self.pool.shutdown(wait=True,cancel_futures=True)
                closed=self.pipe.close(timeout=.25)
                stats=self.pipe.stats()
                self.bot.joy_cancelled=None
                timing.emit(dict(event='session',variant=self.variant,role=self.k,
                                 status='closed' if closed else 'planner_draining',stats=stats))


def run(team,count,steps,port):
    """One local model worker and one control loop per actor. No session per step."""
    team.team_runtime.check_memory(loading=True)
    slots='ABCDEF'[:count]
    job=secrets.token_hex(12)
    root=f'{os.getppid()}/{port}'
    stop=threading.Event()
    totals=dict.fromkeys(slots,0)
    def progress(k,n,total):
        totals[k]=total
        if os.getenv('AUTOPLAY_MC_PROGRESS')=='1':
            print('MC_PROGRESS '+__import__('json').dumps(['执行中',n,sum(totals.values())]),flush=True)
    with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
        workers=stack.enter_context(team.team_runtime.session(slots,compact=True))
        bots={}
        for k in slots:
            bots[k]=team.mc_controller.start('127.0.0.1',port,'AutoTeam_'+k,survival=True)
            stack.callback(bots[k].stop)
        previous=team.game_context.previous('minecraft')
        actors={k:Actor(team,bots[k],k,job,folder,steps,
                       team.recent_feedback(root,[k],previous),team.visited(root),root,stop,progress,single=count==1)
                for k in slots}
        if count==1:
            actors['A'].run()
        else:
            with ThreadPoolExecutor(max_workers=count,thread_name_prefix='joy-mc') as pool:
                futures=[pool.submit(copy_context().run,a.run) for a in actors.values()]
                try:
                    for f in futures:
                        f.result()
                finally:
                    stop.set()
        net={k:team.displacement(a.origin,a.after.get('pos')) for k,a in actors.items()}
        def field(name):
            return {k:a.after.get(name) for k,a in actors.items()}
        result=dict(game='minecraft',precision='4bit',workers=workers,
                    roles={k:a.role for k,a in actors.items()},inputs=sum(a.total for a in actors.values()),
                    perRole={k:a.total for k,a in actors.items()},
                    results={k:a.result for k,a in actors.items() if a.result},
                    collected={k:a.collected for k,a in actors.items()},
                    completed={k:a.completed for k,a in actors.items()},
                    travel=[round(a.after.get('travel') or a.bot._travel,2) for a in actors.values()],
                    inventory=field('inventory'),health=field('health'),food=field('food'),safety=field('safety'),
                    scoreLabel='净位移',score=' / '.join(str(n) if n is not None else '未知' for n in net.values()),
                    net=net,joy={k:dict(status=a.counts,stats=a.pipe.stats()) for k,a in actors.items()})
        result['travel']=dict(zip(slots,result['travel']))
        return result
