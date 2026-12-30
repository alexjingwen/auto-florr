"""Regression cases for guarded live actions. No browser or network access."""

import unittest
from unittest.mock import patch
import route38
import team_mc
import team_live


class PolicyTests(unittest.TestCase):
    def test_only_requested_full_hold(self):
        for text in ('TAP W','HOLD W+Space','HOLD W+Shift','HOLD D','HOLD W\nCLICK 2 3','WAIT','W'):
            self.assertIsNone(route38.decode(text,'W',False))
        self.assertIsNone(route38.decode('HOLD W','w',True))
        self.assertEqual(route38.decode('HOLD W+Space','w',True)['keys_33ms'],[['w','Space']]*6)
        self.assertEqual(route38.decode('HOLD S','S',False)['keys_33ms'],[['s']]*6)

    def test_no_route_planner_for_emergencies_or_schematic(self):
        with patch.object(route38,'motion') as m:
            role=dict(task='play',route=dict(direction='前',climb=False))
            self.assertIsNone(team_mc.visual_walk(dict(mode='offscreen'),dict(role,urgent=True)))
            self.assertIsNone(team_mc.visual_walk(dict(mode='schematic'),role))
            m.assert_not_called()

    def test_guard_does_not_mask_new_risk(self):
        risk=dict(enemy=None,wet=False,escaping=False,night=False)
        state=dict(gameMode='survival',health=3,safety=risk,inventory=[['oak_log',1]])
        self.assertIsNone(team_mc.emergency_roles({'A':state}))
        self.assertTrue(team_mc.emergency_roles({'A':state},{'health':{'A':5}}))
        for change in (dict(wet=True),dict(enemy='zombie'),dict(night=True),dict(escaping=True)):
            altered=dict(state,safety=dict(risk,**change))
            self.assertFalse(team_mc.stable_critical(altered))
            self.assertTrue(team_mc.emergency_roles({'A':altered}))
        self.assertFalse(team_mc.stable_critical(dict(state,safety={})))
        self.assertTrue(team_mc.shelter_now({'A':dict(state,safety=dict(risk,enemy='zombie'))},True))

    def test_validation_screen_never_calls_model(self):
        with patch.object(route38,'enabled',return_value=True), patch.object(route38,'ask') as ask:
            self.assertIsNone(team_live.quick_menu({},dict(A='afk',B='lost')))
            self.assertIsNone(team_live.quick_menu({},dict(A='playing',B='unknown')))
            ask.assert_not_called()

    def test_last_hit_protection(self):
        state=dict(gameMode='survival',health=.023,food=17,inventory=[['dirt',5],['oak_log',4]],
                   safety=dict(wet=False,night=False,escaping=False,enemy=None))
        self.assertTrue(team_mc.one_hit_exposed(state))
        self.assertTrue(team_mc.shelter_now({'A':state},True))
        self.assertFalse(team_mc.one_hit_exposed(dict(state,food=18)))
        self.assertFalse(team_mc.one_hit_exposed(dict(state,inventory=[['apple',1]])))
        self.assertFalse(team_mc.one_hit_exposed(dict(state,safety=dict(wet=True))))

    def test_local_planner_rejects_truncation_and_stale_answers(self):
        import json
        from unittest.mock import MagicMock
        reply=MagicMock()
        response=reply.open.return_value.__enter__.return_value
        with patch.object(route38.urllib.request,'build_opener',return_value=reply):
            def respond(reason):
                response.read.return_value=json.dumps({'choices':[{
                    'finish_reason':reason,'message':{'content':'{}'}}]}).encode()
                return route38.local_plan({'model':'old','messages':[]})
            with self.assertRaises(OSError):
                respond('length')
            with patch.object(route38.time,'monotonic',side_effect=[5,22]):
                with self.assertRaises(TimeoutError):
                    respond('stop')
            self.assertEqual(respond('stop'),'{}')
            req=reply.open.call_args[0][0]
            self.assertTrue(req.full_url.startswith('http://127.0.0.1:11439/'))
            self.assertFalse(req.has_header('Authorization'))
            self.assertEqual(json.loads(req.data)['model'],route38.MODEL)

    def test_roster_shares_stateless_worker_and_restores_context(self):
        from contextlib import contextmanager
        import team_runtime
        @contextmanager
        def server(slots,compact):
            self.assertEqual(tuple(slots),('A',))
            yield {'A':dict(pid=10,port=100,steering=True)}
        outer=team_runtime._active.get()
        with patch.object(team_runtime,'session',server):
            with team_live.florr_workers(('A','B'),True) as active:
                self.assertEqual(active['A']['pid'],active['B']['pid'])
                self.assertIsNot(active['A'],active['B'])
                self.assertIs(team_runtime._active.get(),active)
            self.assertIs(team_runtime._active.get(),outer)

    def test_editing_role_is_not_in_actor_roster(self):
        import team_ego
        from types import SimpleNamespace
        from unittest.mock import Mock
        camera=SimpleNamespace(capture=Mock(return_value={'B':'only-active.png'}))
        original=camera.capture
        with patch.object(team_live,'Live') as cls, patch.object(team_live.team_vision,'log'):
            team_ego.watch(camera,None,None,('A','B'))
            self.assertEqual(cls.call_args[0][-1],('B',))
            self.assertEqual(cls.return_value.paused_editors,{'A':'editing'})
            self.assertIs(camera.capture,original)

    def test_retry_banner_suppresses_stale_hud_regardless_of_location(self):
        import tempfile
        from pathlib import Path
        import florr_status
        import cv2
        import numpy as np
        with tempfile.TemporaryDirectory() as d:
            png=str(Path(d)/'frame.png')
            frame=np.zeros((853,1384,3),np.uint8)
            frame[60:114,18:78]=(10,210,210)
            cv2.imwrite(png,frame)
            self.assertEqual(florr_status.classify(png),'playing')
            mask=florr_status.labels()['reconnecting']
            h,w=mask.shape
            for y,x in ((90,225),(640,845)):
                sample=frame.copy()
                sample[y:y+h,x:x+w][mask>0]=255
                cv2.imwrite(png,sample)
                self.assertEqual(florr_status.classify(png),'reconnecting')

    def test_recipe_output_is_an_independent_decision(self):
        role=dict(product='stick',evidence='用于制作工具，木板足够',verify='stick 入包')
        self.assertTrue(team_mc.craft_consistent(role,'stick'))
        self.assertFalse(team_mc.craft_consistent(role,'jungle_planks'))
        self.assertFalse(team_mc.craft_consistent(dict(role,product='none'),'stick'))
        self.assertFalse(team_mc.craft_consistent(dict(role,verify='jungle_planks 入包'),'stick'))
        self.assertFalse(team_mc.craft_consistent(dict(role,evidence='oak_planks 用于建造'),'stick'))
        self.assertFalse(team_mc.craft_consistent(dict(evidence='未知'),'stick'))

    def test_inertia_is_not_an_obsolete_step(self):
        before=dict(pos=dict(x=1.5,y=64,z=20.66),yaw=1.25)
        def moved(x=1.5,z=20.645):
            return dict(before,pos=dict(x=x,y=64,z=z))
        self.assertTrue(team_mc.same_walk(before,moved()))
        self.assertFalse(team_mc.same_walk(before,moved(z=20.51)))
        self.assertFalse(team_mc.same_walk(moved(x=1.99),moved(x=2.01)))
        self.assertFalse(team_mc.same_walk(before,dict(moved(),yaw=1.45)))
        self.assertFalse(team_mc.same_walk(before,dict(moved(),pos=None)))

    def test_falling_frame_is_reobserved_once(self):
        state=dict(pos=dict(y=64.766),health=20,gameMode='survival',safety=dict(wet=False))
        role=dict(route=dict(direction='前'))
        check=lambda s,r,n:team_mc.settling_step(dict(y=65),s,r,n)
        self.assertTrue(check(state,role,1))
        self.assertFalse(check(dict(state,pos=dict(y=64)),role,1))
        self.assertFalse(check(state,role,0))
        self.assertFalse(check(state,dict(role,urgent=True),1))
        self.assertFalse(check(dict(state,safety=dict(enemy='skeleton')),role,1))
