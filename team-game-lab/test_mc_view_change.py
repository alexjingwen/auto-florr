"""Offline regression tests for Minecraft projection changes, based on PR #4."""
import json
import os
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from adaptive_loop import AdaptiveLoop


FIRST = '第一人称区块渲染'
MAP = '俯视状态示意图'
GOAL = '收集 [inventory:oak_log=3]'
GAME = dict(id='minecraft:test', name='Minecraft')
MODEL = dict(id='mlx:lumine2')


def plan(label):
    return dict(task=label+'任务', system=label+'规则', mission='取得原木', stage='continue',
                evidence=label+'条件', route=label+'路线', sources='无')


def row(decision):
    return dict(decision.metadata(), shot=decision.frames[-1], commands=[dict(applied=['W'])],
                modelKeys=['W'], raw='previous action', parseOk=True, ignored=[])


@patch.dict(os.environ, AUTOPLAY_QWEN='1', AUTOPLAY_RESEARCH='0')
class ViewChangeTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        def start(setting):
            mock = setting.start()
            self.addCleanup(setting.stop)
            return mock
        start(patch('qwen_planner.CACHE', self.root))
        start(patch('urllib.request.urlopen', side_effect=AssertionError('offline')))
        self.ask = start(patch('qwen_planner.ask'))

    def loop(self, goal=GOAL):
        loop = AdaptiveLoop(GAME, MODEL, goal, 'minecraft', 'agent-v1.2:test')
        loop.planner.profile = dict(game='Minecraft')
        return loop

    def observe(self, loop, view, rows=(), index=0):
        frame = self.root / f'view-{index}.png'
        frame.write_bytes(f'{view}-{index}'.encode())
        state = dict(view=view, inventory=[['oak_log',1]], acceptance=dict(
            item='oak_log', target=3, observed=1, remaining=2, complete=False))
        return loop.observe(frame, state, rows)

    def test_change_in_both_directions_replans_without_old_visual_context(self):
        for old, new in ((FIRST,MAP),(MAP,FIRST)):
            with self.subTest(old=old):
                loop = self.loop()
                self.ask.side_effect = [plan(old),plan(new)]
                first = self.observe(loop, old)
                next_view = self.observe(loop, new, [row(first)], 1)
                self.assertGreater(next_view.version, first.version)
                self.assertEqual(next_view.frames, [str(self.root/'view-1.png')])
                self.assertEqual((next_view.history,next_view.observation['recent']), ([],[]))
                self.assertEqual(next_view.observation['stalled'], 0)
                prompt = self.ask.call_args.args[0]
                self.assertIn('"remaining":2', prompt)
                for text in (prompt, next_view.control_prompt()):
                    self.assertIn(new, text)
                    self.assertNotIn(old, text)
                self.assertIn(new+'任务',next_view.instruction)

    def test_worker_must_not_publish_an_old_task_after_view_change(self):
        started, release = threading.Event(), threading.Event()
        loop = self.loop()
        def answer(prompt, frame):
            if Path(frame).name == 'view-1.png':
                started.set()
                if not release.wait(5):
                    raise AssertionError('worker timeout')
                return plan('旧视图迟到')
            return plan(FIRST if Path(frame).name == 'view-0.png' else MAP)
        self.ask.side_effect = answer
        first = self.observe(loop,FIRST)
        rows = [row(first)]
        loop.planner.last_start -= 10
        self.observe(loop,FIRST,rows,1)
        worker = loop.planner.worker
        try:
            self.assertTrue(started.wait(2))
            blocked = self.observe(loop,MAP,rows,2)
            self.assertEqual((blocked.version,blocked.history,blocked.observation['recent']), (0,[],[]))
        finally:
            release.set()
            worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertNotIn('旧视图迟到',loop.planner.stages.path.read_text())
        current = self.observe(loop,MAP,rows,3)
        self.assertTrue(current.version)
        self.assertIn(MAP+'任务', current.instruction)
        self.assertNotIn('旧视图迟到',self.ask.call_args.args[0])
        self.assertEqual(current.history,[])

    def test_return_to_original_view_during_refresh_still_invalidates_history(self):
        loop = self.loop()
        self.ask.side_effect = [plan(FIRST),plan('重新观察')]
        first = self.observe(loop,FIRST)
        rows = [row(first)]
        with patch.object(loop.planner,'worker') as worker:
            worker.is_alive.return_value = True
            self.assertEqual(self.observe(loop,MAP,rows,1).version, 0)
            self.assertEqual(self.observe(loop,FIRST,rows,2).version, 0)
        current = self.observe(loop,FIRST,rows,3)
        self.assertEqual(current.history,[])
        self.assertEqual(current.observation['recent'],[])
        self.assertIn('重新观察',current.instruction)

    def test_same_view_retains_matched_actions_and_history(self):
        loop = self.loop()
        self.ask.return_value = plan(FIRST)
        first = self.observe(loop,FIRST)
        second = self.observe(loop,FIRST,[row(first)],1)
        self.assertEqual(second.history, ['previous action'])
        self.assertEqual(len(second.frames),2)
        self.ask.assert_called_once()

    def test_explicit_resume_only_reuses_task_for_matching_projection(self):
        self.ask.return_value = plan(FIRST)
        loop = self.loop('[save=slot] '+GOAL)
        first = self.observe(loop,FIRST)
        path = loop.planner.stages.path
        for view in (FIRST,MAP):
            planner = self.loop('[resume=slot] '+GOAL).planner
            planner.stages.bind(planner,dict(view=view))
            self.assertEqual((planner.version, planner.mission, planner.goal), (first.version,'取得原木',GOAL))
            if view == FIRST:
                self.assertEqual(planner.task,FIRST+'任务')
                self.assertTrue(planner.progress)
            else:
                self.assertEqual((planner.task,planner.evidence,planner.progress,planner.recent_tasks),
                                 ('','',[],[]))
                self.assertFalse(planner.stages.route)
        self.assertEqual(json.loads(path.read_text())['mcView'], FIRST)

    def test_old_profile_and_unlabelled_save_do_not_override_new_projection(self):
        self.ask.return_value = plan(FIRST)
        loop = self.loop('[save=slot] '+GOAL)
        self.observe(loop,FIRST)
        path = loop.planner.stages.path
        checkpoint = json.loads(path.read_text())
        checkpoint.pop('mcView', None)
        path.write_text(json.dumps(checkpoint))
        resumed = self.loop('[resume=slot] '+GOAL)
        resumed.planner.profile = None
        self.ask.side_effect = [dict(game='Minecraft',query='wood',same=True),plan(MAP)]
        decision = self.observe(resumed, MAP)
        self.assertNotIn(FIRST, self.ask.call_args.args[0])
        self.assertNotIn(FIRST, decision.instruction)
        self.assertIn(MAP+'任务', decision.instruction)
        self.assertEqual(json.loads(path.read_text())['mcView'], MAP)

    def test_failed_replan_never_reuses_old_action(self):
        loop = self.loop()
        self.ask.side_effect = [plan(MAP),TimeoutError('no new task')]
        first = self.observe(loop,MAP)
        decision = self.observe(loop,FIRST,[row(first)],1)
        self.assertEqual((decision.version,decision.history), (0,[]))
        self.assertNotIn(MAP,decision.instruction)
