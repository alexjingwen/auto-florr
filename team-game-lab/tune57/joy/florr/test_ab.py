"""Protocol tests with in-memory metadata. No network, screenshots or game."""
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ab import Trial
from test_field import Models


class Paired(unittest.TestCase):
    def setUp(self):
        self.events=[]
        self.args=SimpleNamespace(out=Path(__file__).parent,roles='B',mode='paired',
                   live=True,ttl=3,interval=6,seconds=60,resume_b=False)
        self.directory=self.args.out
        self.addCleanup(self.cleanup)
        self.seed=0

    def begin(self):
        with patch.dict(sys.modules,{'florr_actor':SimpleNamespace(scene_change=lambda a,b:abs(a-b))}), \
             patch.object(Trial,'log',lambda obj,event,**kwargs:self.events.append((event,kwargs))), \
             patch('ab.LocalModels',return_value=Models()):
            self.trial=Trial(self.args,self.directory,{})
        self.trial.log=lambda event,**kwargs:self.events.append((event,kwargs))

    def cleanup(self):
        if hasattr(self,'trial'):
            for f in self.trial.fields.values():
                f.pipe.close()

    def frame(self):
        self.seed+=1
        f=self.trial.fields['B']
        with patch('ab.observe',return_value=(dict(risk={'hp':1.},sample=1.,xp=5,
                         reasons=[]),None)):
            return self.trial.request(dict(k='B',op='frame',seq=self.seed,rev=f.rev,cursor=f.cursor,
                     page='same',at=time.time()*1000,size=[40,30],capture_ms=1,stable=True))

    def test_paired_never_mixes_actions(self):
        for mode,phases in [('paired',['serial','joy']),('reverse',['joy','serial'])]:
            self.args.mode=mode
            self.begin()
            first=self.trial.fields['B']
            self.assertEqual(first.mode,phases[0])
            self.frame()
            first.rev=4
            first.cursor=[10,20]
            self.trial.start-=61
            self.assertEqual(self.frame(),{'mode':phases[1]})
            after=self.trial.fields['B']
            self.assertTrue(first.pipe.stats()['closed'])
            self.assertIsNot(first.pipe,after.pipe)
            self.assertIsNone(after.active)
            self.assertIsNone(after.pending)
            self.assertEqual((after.rev,after.cursor),(4,[10,20]))
            self.assertFalse(after.check(dict(ticket=4,page='same'))['allow'])
            self.trial.start-=61
            self.assertEqual(self.frame(),{'stop':'limit_or_cancel'})
            self.cleanup()

    def test_offline_never_loads_actor_without_explicit_entry(self):
        self.begin()
        with patch('ab.observe',return_value=(None,'offline')):
            reply=self.trial.request(dict(k='B',op='frame',at=time.time()*1000,size=[40,30]))
        self.assertEqual(reply,{'stop':'offline'})
        self.assertEqual(self.trial.models.results,[])
        self.assertFalse(self.trial.fields['B'].pending)


if __name__=='__main__':
    unittest.main()
