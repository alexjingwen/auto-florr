import unittest, tempfile, json, threading, time, os
from pathlib import Path
from unittest.mock import patch
import numpy as np
import cv2
import actor_priority,team_mc,joytwin,joy_mc,joy_trace

def wet(level):
    return dict(health=20,life=2,safety=dict(wet=True,oxygen=level),gameMode='survival',inventory=[],pos={})

class Signals(unittest.TestCase):
    def test_breath(self):
        old={'health':{'A':20},'safety':{'A':wet(15)['safety']}}
        self.assertIsNone(team_mc.new_emergency({'A':wet(15)},old))
        self.assertIsNone(team_mc.new_emergency({'A':wet(16)},old))
        self.assertIsNone(team_mc.new_emergency({'A':wet(None)},old))
        self.assertTrue(team_mc.new_emergency({'A':wet(12)},old)['A']['urgent'])
        self.assertTrue(team_mc.new_emergency({'A':wet(0)},old)['A']['urgent'])
        self.assertFalse(actor_priority.losing_air({'wet':False,'oxygen':0},old['safety']['A']))
        self.assertTrue(joy_mc.unsafe(wet(15),wet(14)))
    def test_actor_receives_reading_not_selected_action(self):
        old=[dict(observedRisk=dict(A=wet(16)))]
        with patch('team_vision.infer_step',return_value={'action':None}) as mock:
            out=team_mc.predict_step('A',dict(state=wet(10),path='v.png'),dict(urgent=True),old)
        self.assertIn('氧气读数 10',mock.call_args.args[2])
        self.assertIn('上次 16',mock.call_args.args[2])
        self.assertIsNone(out['action'])
    def test_proposal_is_relative_to_visual_change(self):
        a=np.zeros((336,336,3),np.uint8)
        self.assertIsNone(joytwin.changed_region(a,a))
        self.assertIsNone(joytwin.changed_region(a,a+200))
        for x,y in [(5,30),(191,207),(73,277)]:
            b=a.copy()
            b[y:y+37,x:x+36]=240
            self.assertEqual(joytwin.changed_region(a,b),[x,y,x+36,y+37])
    def test_latest_and_fresh_only(self):
        start=threading.Event();release=threading.Event();calls=[]
        class Service:
            def scene(self,x,*args):
                calls.append(int(x[2,2,1]))
                if len(calls)==1:
                    start.set();release.wait(1)
                return np.ones(384,np.float32)/np.sqrt(384)
            def close(self):pass
        mod=joytwin.Latest(Service())
        try:
            def pic(v):return cv2.imencode('.png',np.full((60,80,3),v,np.uint8))[1].tobytes()
            mod.offer('A',(1,),pic(1))
            self.assertTrue(start.wait(1))
            for i in range(2,17):mod.offer('A',(1,),pic(i))
            self.assertLessEqual(len(mod.waiting),1)
            release.set()
            deadline=time.monotonic()+2
            while mod.active and time.monotonic()<deadline:time.sleep(.01)
            self.assertEqual(calls,[1,16])
            self.assertIsNone(mod.evidence('A',(2,),pic(16)))
            self.assertIsNone(mod.evidence('B',(1,),pic(16)))
            self.assertIsNone(mod.evidence('A',(1,),pic(1)))
        finally:
            release.set()
            mod.close()
    def test_closed_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(InterruptedError):
                with joy_trace.recording('mc','A',directory=tmp) as rec:
                    joy_trace.event('observation',frame='a')
                    raise InterruptedError()
            self.assertEqual(joy_trace.verify(rec.dir)['reason'],'InterruptedError')
    def test_shutdown_veto(self):
        with tempfile.TemporaryDirectory() as t:
            e=joy_mc.Engine('A',t)
            try:
                path=Path(t)/'sample'
                path.write_bytes(b'1')
                gate=threading.Event()
                def choose(frozen):
                    gate.wait(.2)
                    return {'A':{'task':'play','delegated':True}}
                views=dict(A=dict(path=str(path),state=wet(10)))
                e.start_plan(views,'mission',choose)
                result=e.collect(views,'mission',lambda:{'A':dict(urgent=True)})
                self.assertTrue(result['A']['urgent'])
                gate.set()
                self.assertIsNone(e.collect(views,'mission',lambda:None))
            finally:e.close()

if __name__=='__main__':unittest.main()
