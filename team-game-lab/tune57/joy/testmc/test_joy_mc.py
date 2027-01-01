"""只用模拟控制器和本机管道，不连接游戏、不加载模型。"""
from contextlib import contextmanager, ExitStack
from collections import deque
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import contextvars
import json
import os
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import team_mc as mc
import joy_mc
import mc_controller
import mc_trace as timing


def state():
    return dict(life=0,gameMode='survival',activeWindow=None,joyScreen='main',
                health=20,food=20,inventory=[],selected=None,
                safety=dict(enemy=None,night=False,wet=False),pos=dict(x=1,y=4,z=2),
                yaw=0,blocks=[],options=[])


def reply(*keys):
    return dict(action=dict(mouse=dict(dx=0,dy=0,wheel=0),
                            keys_33ms=[list(keys) for _ in range(6)]))


class Fake:
    def __init__(self):
        self.live=state()
        self.pending=False
        self.actions=[]
        self.releases=0
        self.frames=[]
        self.options=[]
        self._travel=0
        self.started=threading.Event()
        self.infer_during=threading.Event()
        self.owner=None
        self.stopped=False

    def own(self):
        if self.owner is None:
            self.owner=threading.get_ident()
        assert self.owner==threading.get_ident()

    def render_view(self,path):
        self.own()
        self.frames.append(bool(self.pending))
        path.write_text(str(len(self.frames)))
        return dict(mode='offscreen',state=deepcopy(self.live),path=str(path))

    def _request(self,cmd,timeout):
        self.own()
        assert cmd['type'] in ('state','risk')
        return dict(data=deepcopy(self.live))

    def joy_begin(self,action,guard,continuous,announce):
        self.own()
        assert not self.pending
        self.pending=True
        self.start=round(time.time()*1000)
        self.actions.append((action,guard))
        self.started.set()
        return announce

    def joy_end(self):
        self.own()
        assert self.pending
        if self.frames[-1]:
            assert self.infer_during.wait(1)
        self.pending=False
        self.live['pos']['x']+=.1
        return dict(idle=False,held=['w'],joyTime=dict(start=self.start,first=self.start,end=round(time.time()*1000)))

    def joy_release(self):
        self.own()
        self.releases+=1
        self.pending=False

    def perform(self,index):
        assert self.joy_check()
        self.options.append(index)
        self.live['inventory']=[]
        self.live['options']=[]
        return dict(ok=True,detail='done')

    def apply(self,action):
        self.own()
        self.actions.append((action,None))
        now=int(time.time()*1000)
        self.last_input=dict(idle=False,held=[],joyTime=dict(start=now,first=now,end=now))
        return [self.last_input]

    def stop(self):
        self.stopped=True


class PipeTests(unittest.TestCase):
    def test_throughput_skips_overlap_and_separates_trials(self):
        rows=[dict(event='step',role='A',variant='joy',status='sent',
                   step=n,capture=a,firstInput=b,feedback=c)
              for n,a,b,c in [(1,0,20,240),(2,80,265,500),(1,1200,1210,1450)]]
        result=timing.summary(rows)[0]
        self.assertEqual(result['observedSeconds'],.75)
        self.assertEqual(result['sentPerSecond'],4)
        self.assertEqual(result['latency']['firstGapMs']['n'],1)
        self.assertEqual(result['latency']['firstGapMs']['p50'],245)

    def make(self):
        r,w=os.pipe()
        self.addCleanup(os.close,w)
        stdout=os.fdopen(r,'rb',buffering=0)
        self.addCleanup(stdout.close)
        proc=SimpleNamespace(stdout=stdout,poll=lambda:0)
        ctrl=mc_controller.Controller(proc)
        ctrl._write=lambda cmd: None
        return ctrl,w

    def test_interleaved_replies(self):
        for order in ((0,1),(1,0)):
            c,w=self.make()
            messages=[dict(id=1,type='inputResult',idle=False),dict(id=2,type='stateResult',ok=True)]
            os.write(w,b'{"id":1,"type":"joyStarted"}\n'+b''.join(
                (json.dumps(messages[n])+'\n').encode() for n in order))
            self.assertTrue(c.joy_begin(reply('W')['action'],{},True,True))
            with self.assertRaises(RuntimeError):c.joy_begin({}, {},True)
            with self.assertRaises(RuntimeError):c.perform(0)
            self.assertEqual(c._request(dict(type='state'),.1),messages[1])
            self.assertEqual(c.joy_end(),messages[0])

    def test_rejection_does_not_wait_for_start(self):
        c,w=self.make()
        os.write(w,b'{"id":1,"type":"inputResult","idle":true,"detail":"stale"}\n')
        self.assertFalse(c.joy_begin({}, {},True,True))
        self.assertEqual(c.joy_end()['detail'],'stale')

    def test_baseline(self):
        c,w=self.make()
        os.write(w,b'{"id":1,"type":"inputResult","idle":true}\n')
        self.assertEqual(c.apply(reply()['action']),[])

    def test_cancel_pending_native(self):
        c,w=self.make()
        commands=[]
        c._write=commands.append
        c.joy_cancelled=lambda:True
        os.write(w,b'{"id":2,"type":"joyReleased","ok":true}\n{"id":1,"type":"receipt","ok":false}\n')
        self.assertFalse(c.perform(0)['ok'])
        self.assertEqual([x['type'] for x in commands],['perform','joyRelease'])

    def test_render_scope_mismatch(self):
        c,w=self.make()
        frame=dict(id=1,type='renderResult',ok=True,joyFrame=dict(life=1,screen='main'))
        data=dict(id=2,type='stateResult',ok=True,data=state())
        os.write(w,(json.dumps(frame)+'\n'+json.dumps(data)+'\n').encode())
        with patch.dict(os.environ,AUTOPLAY_JOY_MC='1'):
            self.assertTrue(c.render_view(__file__)['joyInvalid'])


class LoopTests(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        self.tmp=self.stack.enter_context(tempfile.TemporaryDirectory())
        self.trace=str(Path(self.tmp)/'trace.jsonl')
        self.stack.enter_context(patch.dict(os.environ, AUTOPLAY_JOY_MC='1',
             AUTOPLAY_JOY_MC_TRACE=self.trace,AUTOPLAY_MC_MISSION='测试',
             AUTOPLAY_JOY_MC_PREFETCH='1', AUTOPLAY_JOY_MC_FRAME_TTL='3'))
        for target in ('team_mc.team_runtime.check_memory','team_mc.publish_view',
                       'team_mc.team_vision.log','team_mc.mc_guide.guide_snapshot',
                       'team_mc.qwen.BackgroundGuide','team_mc.game_context.previous',
                       'team_mc.team_vision.review_sample','retrieve56.library'):
            self.stack.enter_context(patch(target,return_value={} if target=='retrieve56.library' else None))
        self.stack.enter_context(patch('team_mc.strategy55.recent_samples',return_value=deque(maxlen=32)))
        self.stack.enter_context(patch('team_mc.visited',return_value=[]))
        self.stack.enter_context(patch('team_mc.recent_feedback',return_value=[]))
        self.fake=Fake()
        self.infer=self.stack.enter_context(patch('team_mc.team_vision.infer_step'))
        self.plan=self.stack.enter_context(patch('team_mc.plan'))
        self.plan.return_value={'A':joy_mc.delegate(),'B':joy_mc.delegate()}
        self.stop=threading.Event()

    def actor(self,n=1):
        a=joy_mc.Actor(mc,self.fake,'A','task',self.tmp,n,[],[],'scope',self.stop,lambda *_:None)
        return a

    def rows(self):
        return [r for r in map(json.loads,Path(self.trace).read_text().splitlines()) if r['event']=='step']

    def test_slow_plan_overlaps_motion_and_followup_inference(self):
        barrier=threading.Event()
        self.addCleanup(barrier.set)
        self.plan.side_effect=lambda *a,**kw: (barrier.wait(1) or True) and {'A':dict(task='wait')}
        frames=[]
        def predict(slot,path,*args,**kwargs):
            frames.append(Path(path).read_text())
            if self.fake.pending:
                self.fake.infer_during.set()
            return reply('w' if len(frames)==1 else 'a')
        self.infer.side_effect=predict
        a=self.actor(2)
        a.run()
        barrier.set()
        self.assertTrue(a.pipe.close(timeout=1))
        self.assertEqual(frames,['1','2'])
        self.assertEqual([x['keys_33ms'][0] for x,_ in self.fake.actions],[['w'],['a']])
        self.assertEqual(self.fake.frames,[False,True])
        self.assertEqual(a.total,2)
        self.assertTrue(self.rows()[1]['prefetchUsed'])
        self.assertTrue(self.fake.infer_during.is_set())
        self.assertEqual(self.plan.call_count,1)

    def test_stale_frame_never_dispatched(self):
        self.infer.side_effect=lambda *a,**kw:(time.sleep(.02),reply('w'))[-1]
        with patch.dict(os.environ,AUTOPLAY_JOY_MC_FRAME_TTL='.005'):
            self.actor().run()
        self.assertFalse(self.fake.actions)
        self.assertTrue(self.fake.releases)
        self.assertEqual(self.rows()[0]['status'],'stale')

    def test_base_reports_timing_in_original_loop(self):
        @contextmanager
        def session(slots,compact):
            yield dict(A={})
        self.plan.return_value={'A':dict(task='play',text='复核前路',delegated=True,views=1,verify='检查通路')}
        self.infer.return_value=dict(reply('w'),inferSec=.23)
        with patch.dict(os.environ,AUTOPLAY_JOY_MC='0'),patch.object(
                mc.team_runtime,'session',session),patch.object(
                mc.team_runtime,'parallel',lambda slots,fn:{k:fn(k) for k in slots}),patch.object(
                mc.mc_controller,'start',return_value=self.fake),patch.object(
                mc,'admission',return_value=(True,0)),patch.object(
                mc,'responsive_plan',lambda choose,*_:choose()),patch.object(
                mc.game_skill,'load',return_value=('test',None)):
            result=mc.run(1,1,1234)
        self.assertEqual(result['inputs'],1)
        line=self.rows()[0]
        self.assertEqual((line['variant'],line['status'],line['modelMs']),('base','sent',230))
        for field in ('inferMs','frameToFirstMs','frameToAckMs','captureToAckMs','frameToFeedbackMs'):
            self.assertIn(field,line)

    def test_no_prefetch(self):
        self.infer.return_value=reply('w')
        with patch.dict(os.environ,AUTOPLAY_JOY_MC_PREFETCH='0'):
            self.actor(2).run()
        self.assertEqual(self.fake.frames,[False,False])
        self.assertTrue(all(r['variant']=='joy-no-prefetch' for r in self.rows()))
        self.assertEqual(len(self.fake.actions),2)

    def test_prefetch_cannot_dispatch_inventory_change(self):
        gate=threading.Event()
        self.addCleanup(gate.set)
        self.plan.side_effect=lambda *a,**kw: (gate.wait(2) or True) and {'A':joy_mc.delegate()}
        def predict(*args,**kw):
            if self.fake.pending:
                self.fake.infer_during.set()
                return reply('Ctrl','Q')
            return reply('w')
        self.infer.side_effect=predict
        a=self.actor(2)
        a.run()
        gate.set()
        self.assertTrue(a.pipe.close(timeout=1))
        self.assertEqual(self.fake.frames,[False,True,False])
        self.assertTrue(self.rows()[0]['prefetchDiscarded'])
        self.assertTrue(all(x['keys_33ms'][0]==['w'] for x,_ in self.fake.actions))

    def test_stop_on_memory_pressure(self):
        self.infer.side_effect=mc.team_runtime.ResourceBusy('busy')
        with self.assertRaises(mc.team_runtime.ResourceBusy):
            self.actor().run()
        self.assertFalse(self.fake.actions)
        self.assertTrue(self.fake.releases)

    def test_bad_packet_is_not_progress(self):
        self.infer.side_effect=[dict(action={'mouse':{}}),dict(action={'keys_33ms':'W'})]
        self.actor(2).run()
        self.assertFalse(self.fake.actions)
        self.assertEqual([r['verify'] for r in self.rows()],['invalid','invalid'])

    def test_recheck_before_dispatch(self):
        for change in (dict(life=1),dict(activeWindow='container'),dict(health=0),
                       dict(selected='new'),dict(safety={'enemy':'hostile'})):
            self.fake.live=state()
            self.infer.side_effect=lambda *a,**kw:(self.fake.live.update(change),reply('q'))[-1]
            self.actor().run()
            self.assertFalse(self.fake.actions)

    def test_emergency_uses_existing_actor(self):
        self.fake.live['safety']['enemy']='hostile'
        self.infer.return_value=reply('w')
        self.actor().run()
        self.assertTrue(self.fake.actions[0][0]['urgent'])
        self.assertFalse(self.plan.called)

    def test_cancel_before_dispatch(self):
        self.infer.side_effect=lambda *a,**kw:(self.stop.set(),reply('w'))[-1]
        self.actor().run()
        self.assertFalse(self.fake.actions)
        self.assertTrue(self.fake.releases)

    def test_no_retry_on_invalid_or_idle(self):
        self.infer.side_effect=[dict(action=None,parseError='invalid'),reply()]
        self.plan.return_value={'A':joy_mc.delegate()}
        self.actor(2).run()
        self.assertFalse(self.fake.actions)
        self.assertEqual([r['status'] for r in self.rows()],['invalid','idle'])

    def test_keyboard_drop_not_filtered_or_replayed(self):
        self.infer.return_value=reply('Ctrl','Q')
        self.actor().run()
        self.assertEqual(len(self.fake.actions),1)
        self.assertEqual(self.fake.actions[0][0]['keys_33ms'],[['Ctrl','Q']]*6)

    def test_plan_changes_version_and_discard_checked_once(self):
        self.fake.live.update(inventory=[['sand',1]],options=[
            dict(kind='discard',count=1,slot=15,token='stamp',amount=1,name='sand')])
        text,route=next(iter(mc.interactions(self.fake.live).items()))
        self.plan.return_value={'A':dict(task='play',text=text,route=route)}
        a=self.actor(2)
        def predict(*args,**kw):
            for _ in range(100):
                if a.pipe.stats()['ready']:
                    break
                time.sleep(.002)
            return reply()
        self.infer.side_effect=predict
        a.run()
        self.assertEqual(self.fake.options,[0])
        self.assertEqual(a.completed,[dict(kind='discard',name='sand')])
        self.assertEqual(a.total,1)
        self.assertEqual(self.rows()[1]['version'],1)

    def test_dispatch_mode_and_independent_workers(self):
        marker=contextvars.ContextVar('worker')
        bots=[Fake(),Fake()]
        @contextmanager
        def session(slots,compact):
            token=marker.set('owned')
            try:yield {}
            finally:marker.reset(token)
        def predict(slot,*args,**kw):
            self.assertEqual(marker.get(),'owned')
            return reply('Q')
        self.infer.side_effect=predict
        with patch.object(mc.team_runtime,'session',session),patch.object(
                mc.mc_controller,'start',side_effect=bots):
            result=mc.run(2,1,1234)
        self.assertEqual(result['perRole'],dict(A=1,B=1))
        self.assertEqual([b.actions[0][1]['role'] for b in bots],['A','B'])
        self.assertTrue(all(b.stopped for b in bots))
        self.assertEqual(len(timing.summary(self.rows())),2)
