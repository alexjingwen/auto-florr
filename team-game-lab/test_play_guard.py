import unittest
import threading
from unittest.mock import patch,Mock
import compact_act_server as guard
import team_live, team_plan, florr_actor
from background_games import BackgroundGames

class GuardTests(unittest.TestCase):
    @patch('compact_act_server.sys.platform','darwin')
    @patch('compact_act_server.shutil.disk_usage')
    @patch('compact_act_server.subprocess.check_output')
    def test_resource_status(self,read,disk):
        read.side_effect=['1','free 11%','used = 8300M','1','free 35%','used = 8G']
        disk.return_value=Mock(free=70*2**30)
        with self.assertRaisesRegex(guard.ResourceBusy,'11%'):
            guard.check_memory()
        self.assertEqual(guard.resource_issue(),'')

    def test_pause_wins_over_recovery(self):
        pool=BackgroundGames('python','test','.',{})
        j=dict(state='running',_pause=True)
        with pool.lock:
            pool._resource_wait(j,'pressure')
        self.assertEqual(j['state'],'paused')

    @patch('team_runtime.check_memory',side_effect=[guard.ResourceBusy('test'),None])
    def test_live_retries_only_resource_errors(self,check):
        live=team_live.Live(Mock(),Mock(),None,'AB')
        live.cancel=Mock()
        live.cancel.is_set.return_value=False
        live._play_session=Mock()
        live.play()
        live.cancel.wait.assert_called_once_with(10)
        live._play_session.assert_called_once()
        self.assertEqual(live.resource_wait,'')

    def test_moving_pointer_is_not_moving_terrain(self):
        row=dict(roles={'A':'play'},score={'A':15},inputs={'A':{'dx':12}},terrainChange={'A':.01})
        self.assertEqual(team_plan.stalled_roles('A',[row]*3),['A'])

    @patch('qwen_planner.send_plan')
    def test_static_fight_with_xp_is_progress_and_stalled_attack_is_not_relabelled(self,send):
        recent=[dict(roles={'A':'play','B':'play'},score={'A':xp,'B':20},
                     terrainChange={'A':.01,'B':.01}) for xp in (20,27,34)]
        frames={'A':__file__,'B':__file__}
        self.assertEqual(team_plan.stalled_roles(frames,recent),['B'])
        fight=dict(task='play',intent='fight',text='攻击蜜蜂')
        result=dict(roles=dict.fromkeys(frames,fight),strategy='solo',guide=0,brief='test')
        send.return_value=dict(result)
        plan=team_plan.live_decision(frames,{},dict(recent=recent))
        self.assertEqual(plan['roles']['A'],fight)
        self.assertEqual(plan['roles']['B']['task'],'wait')
        self.assertNotIn('蜜蜂',plan['roles']['B']['text'])
        send.return_value=dict(result,strategy='hold')
        plan=team_plan.live_decision(frames,{},dict(recent=recent))
        self.assertTrue(all(r['task']=='wait' for r in plan['roles'].values()))

    @patch('qwen_planner.send_plan')
    def test_no_guide_requests_deliberation(self,send):
        send.return_value=dict(roles={'A':dict(task='play',text='explore',intent='travel')},
                               brief='explore',guide=0,strategy='solo',basis='new terrain')
        result=team_plan.live_decision({'A':__file__},{},{})
        self.assertTrue(send.call_args.args[0]['enable_thinking'])
        self.assertTrue(result['deep'])

    def test_palette_independent_escape(self):
        try:
            import cv2,numpy as np
        except ImportError:
            self.skipTest('server vision runtime required')
        for color in ((30,80,150),(120,150,30)):
            im=np.full((240,360,3),color,dtype='uint8')
            im[:,205:]=215
            im[:100]=12
            paths=florr_actor.steering_choices(im,'escape')
            self.assertTrue(all(dx<=0 and dy>=0 for dx,dy in paths[:2]))
            sample=florr_actor.scene_sample(im)
            self.assertEqual(florr_actor.scene_change(sample,sample),0)

    def test_job_recovers_when_capacity_returns(self):
        import tempfile,sys,time,os
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            driver=Path(folder)/'demo.py'
            driver.write_text("""print('WEB_RESULT {"game":"dock","inputs":2}')""")
            pool=BackgroundGames(sys.executable,driver,folder,os.environ,delay=0.05)
            gate=threading.Event()
            def check():
                return '' if gate.is_set() else '可用内存 11%'
            original=pool._resource_wait
            def short_wait(job,reason):
                wait=pool.lock.wait_for
                with patch.object(pool.lock,'wait_for',lambda predicate,timeout:wait(predicate,.05)):
                    original(job,reason)
            with patch('ego_driver.available',return_value=True),patch('background_games.resource_issue',check),patch.object(pool,'_resource_wait',short_wait):
                try:
                    pool.control(dict(action='start',game='dock'))
                    for _ in range(100):
                        job=pool.snapshot()['jobs'][0]
                        if job['state']=='resource':break
                        time.sleep(.01)
                    self.assertEqual(job['state'],'resource')
                    self.assertEqual(job['inputs'],0)
                    gate.set()
                    for _ in range(150):
                        job=pool.snapshot()['jobs'][0]
                        if job['inputs']:break
                        time.sleep(.01)
                    self.assertGreaterEqual(job['inputs'],2)
                    self.assertFalse(job['error'])
                finally:
                    pool.shutdown()
