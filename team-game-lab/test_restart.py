import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import compact_act_server as guard
import team_live
import team_mc
import team_runtime


class PressureTests(unittest.TestCase):
    @patch('compact_act_server.time.time',return_value=100)
    def test_fresh_only(self, clock):
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path,'home',return_value=Path(tmp)):
            state = Path(tmp)/'.ollama-token-gateway/logs/mem-watchdog.state.json'
            state.parent.mkdir(parents=True)
            self.assertIsNone(guard.gateway_load())
            for data in ['{','[]','{}', json.dumps(dict(heartbeat=101,raw_pct=.99)),
                         json.dumps(dict(heartbeat=69,raw_pct=.99)),
                         json.dumps(dict(heartbeat=90,raw_pct=2))]:
                state.write_text(data)
                self.assertIsNone(guard.gateway_load())
            state.write_text(json.dumps(dict(heartbeat=90,raw_pct=.92)))
            self.assertEqual(guard.gateway_load(),.92)

    @patch('compact_act_server.sys.platform','darwin')
    @patch('compact_act_server.shutil.disk_usage',return_value=Mock(free=90*2**30))
    @patch('compact_act_server.subprocess.check_output',side_effect=['1','free 40%','used = 0M']*4)
    @patch('compact_act_server.gateway_load',side_effect=[.82,.82,.89,None])
    def test_admission_and_shedding(self,*mocks):
        with self.assertRaises(guard.ResourceBusy):
            guard.check_memory(loading=True)
        guard.check_memory()
        with self.assertRaises(guard.ResourceBusy):
            guard.check_memory()
        guard.check_memory()

    def test_reap_timeout(self):
        proc=Mock()
        proc.poll.return_value=None
        proc.wait.side_effect=[subprocess.TimeoutExpired('owned',5),0]
        team_runtime.stop_owned(proc)
        proc.terminate.assert_called_once()
        proc.kill.assert_called_once()
        self.assertEqual(proc.wait.call_count,2)

    def test_finished_child(self):
        proc=Mock()
        proc.poll.return_value=0
        team_runtime.stop_owned(proc)
        proc.terminate.assert_not_called()
        proc.kill.assert_not_called()


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.live=team_live.Live(Mock(),Mock(),Mock(),'AB')
        self.offline=dict(A='offline',B='lost')

    def test_limit_and_reset(self):
        for delay in [120,240,480,600,600]:
            for _ in range(3):
                self.live.check_screen(self.offline)
            with self.assertRaises(team_live.ModalWait):
                self.live.check_screen(self.offline)
            self.assertEqual(self.live.cooldown,delay)
        for _ in range(20):
            self.live.check_screen(dict(A='playing',B='offline'))
        self.assertEqual(self.live.cooldown,0)

    @patch('team_vision.log')
    def test_screen_change_without_extra_capture(self,log):
        with self.assertRaises(team_live.ModalWait):
            self.live.check_screen(dict(A='afk',B='afk'))
        self.live.camera.states=self.offline
        self.live.cancel=Mock()
        self.live.cancel.wait.return_value=False
        self.live.wait_screen()
        self.live.cancel.wait.assert_called_once_with(10)
        self.live.camera.read.assert_not_called()
        self.live.move.assert_not_called()

    @patch('team_vision.log')
    def test_pause(self,log):
        self.live.blocked=tuple(self.offline.items())
        self.live.pending['A']=1
        self.live.cancel.set()
        self.live.wait_screen()
        self.assertFalse(self.live.pending)
        self.live.camera.read.assert_not_called()

    def test_retry_same_goal_only(self):
        role=dict(task='play',text='look')
        row=dict(roles={'A':role},inputs={'A':0})
        self.assertTrue(team_mc.idle_goal([row],'A',role))
        self.assertFalse(team_mc.idle_goal([row],'B',role))
        self.assertFalse(team_mc.idle_goal([row],'A',dict(role,text='walk')))
        for receipt in [1,None,'RuntimeError',False]:
            row['inputs']['A']=receipt
            self.assertFalse(team_mc.idle_goal([row],'A',role))


class ActionTests(unittest.TestCase):
    def test_distance(self):
        from florr_actor import approaches_button
        button=('确定',652,450,81,25)
        for dx,dy,accepted in [(-15,-15,False),(10,0,True),(0,0,False)]:
            self.assertEqual(approaches_button(button,[125,421],dict(dx=dx,dy=dy,keys=[])),accepted)

    @patch('team_runtime.infer')
    def test_route_uses_only_unchanged_model_output(self,infer):
        from test_actor_progress import corridor
        role=dict(task='play',text='前方连续3格空地',route=dict(direction='前',climb=False))
        view=dict(path='frame',state=corridor())
        act=dict(keys_33ms=[['W'],[]])
        infer.return_value=dict(action=act)
        self.assertIs(team_mc.predict_step('A',view,role,[])['action'],act)
        for wrong in [dict(keys_33ms=[['S']]),dict(keys_33ms=[['LB']]),dict(mouse=dict(dx=1))]:
            infer.return_value=dict(action=wrong)
            self.assertIsNone(team_mc.predict_step('A',view,role,[])['action'])
        infer.reset_mock()
        self.assertIsNone(team_mc.predict_step('A',dict(view,state={}),role,[])['action'])
        infer.assert_not_called()
