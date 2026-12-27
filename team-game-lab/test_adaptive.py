import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from adaptive_loop import AdaptiveLoop
from web_agent import grounded_action, play, score_acceptance


GAME = {"name": "陌生游戏", "id": "custom"}
MODEL = {"id": "mlx:lumine2"}
PLAN = dict(task="选中圆形", system="观察屏幕图案", evidence="分数增加", control="native")


@patch.dict(os.environ, AUTOPLAY_QWEN="1")
class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.frame = self.folder / "0.png"
        self.frame.write_bytes(b"first frame")

    def test_controls(self):
        self.assertIsNone(grounded_action("native"))
        self.assertEqual(grounded_action("key ArrowRight Space")["keys_33ms"], [["ArrowRight"], ["Space"]])
        self.assertEqual(grounded_action("drag 1 2 3 4")["end"], [3, 4])
        for invalid in ("click 0 5", "drag 2 3 4 1001", "key Meta", "key a b c d e", "eval 42"):
            with self.assertRaises(ValueError):
                grounded_action(invalid)

    def test_only_measure_unambiguous_score_goals(self):
        self.assertIsNone(score_acceptance("躲避30秒，得100分", "SCORE 100"))
        for hud in ("HIGH SCORE 100", "HITS 100", "SCORE 100\nSCORE 0"):
            self.assertIsNone(score_acceptance("达到100分", hud)["complete"])
        self.assertTrue(score_acceptance("得分至少100分", "TIME 5  SCORE 102")["complete"])
        self.assertFalse(score_acceptance("100分", "SCORE: 0 remaining time 119")["complete"])

    @patch.dict(os.environ, AUTOPLAY_RESEARCH="0")
    @patch("models.decide")
    @patch("web_agent.browser_step")
    def test_web_rechecks_unverified_done_before_acting(self, step, actor):
        def observe(space, request, env):
            Path(request["frame"]).write_bytes(b"frame")
            return dict(cursor=[20,20], applied=[], hud="SCORE: 0 remaining time 119", ignored=[])
        step.side_effect = observe
        actor.return_value = dict(action={})
        with patch("qwen_planner.CACHE", self.folder), patch("qwen_planner.ask", side_effect=[
                dict(PLAN, stage="start", control="done"), dict(PLAN, control="wait"), PLAN]) as ask:
            summary = play(GAME, "https://example.org", 3, "达到100分", "test", {}, self.folder)
        self.assertEqual((summary["stopped"],summary["nativeSteps"]), ("steps",1))
        self.assertIn('"complete":false', ask.call_args_list[0].args[0])
        self.assertEqual(step.call_count, 4)
        self.assertEqual([r.args[1]["action"] for r in step.call_args_list[1:3]], [{},{}])
        actor.assert_called_once()

    @patch.dict(os.environ, AUTOPLAY_RESEARCH="0")
    @patch("qwen_planner.ask", return_value=PLAN)
    @patch("models.decide", return_value=dict(action={}))
    @patch("web_agent.browser_step")
    def test_score_and_game_over_are_distinct(self, step, actor, ask):
        for hud, outcome in [("SCORE 100","得分目标已达成"), ("SCORE 20\nGAME OVER","GAME OVER")]:
            def observe(space, request, env):
                Path(request["frame"]).write_bytes(b"frame")
                return dict(cursor=[20,20], applied=[], ignored=[],
                            hud="SCORE 0\nAvoid game over!" if "url" in request else hud)
            step.side_effect = observe
            with patch("qwen_planner.CACHE", self.folder):
                summary = play(GAME, "https://example.org", 1, "达到100分", "test", {}, self.folder)
            self.assertEqual((summary["stopped"],summary["nativeSteps"]), (outcome,1))

    def test_mc_switch_discards_previous_view_and_replans(self):
        with patch("qwen_planner.CACHE", self.folder), patch("qwen_planner.ask", return_value=PLAN) as ask:
            loop = AdaptiveLoop(GAME, MODEL, "寻找树木", "minecraft", "agent-v1:game")
            loop.planner.profile = dict(game="MC", system="规则")
            first = loop.observe(self.frame, dict(view="第一人称区块渲染"), [])
            self.assertIn("第一人称区块渲染", ask.call_args.args[0])
            row = dict(first.metadata(), shot=str(self.frame), raw="move", parseOk=True, commands=[{}])
            second = self.folder / "map.png"
            second.write_bytes(b"map")
            view = dict(view="俯视状态示意图")
            with patch.object(loop.planner, "worker") as worker:
                worker.is_alive.return_value = True
                self.assertEqual(loop.observe(second, view, [row]).version, 0)
            current = loop.observe(second, view, [row])
            self.assertEqual((current.frames,current.history,current.observation["recent"]), ([str(second)],[],[]))
            self.assertEqual(ask.call_count, 2)
            for prompt in (ask.call_args.args[0], current.control_prompt()):
                self.assertIn("俯视状态示意图",prompt)
                self.assertNotIn("第一人称",prompt)

    def test_mc_resume_only_reuses_tasks_for_the_same_projection(self):
        with patch("qwen_planner.CACHE", self.folder), patch("qwen_planner.ask", return_value=PLAN):
            loop = AdaptiveLoop(GAME, MODEL, "[save=mc] 寻找树木", "minecraft", "agent-v1:game")
            loop.planner.profile = dict(game="MC", system="规则")
            loop.observe(self.frame, dict(view="第一人称区块渲染"), [])
            for view, expected in (("第一人称区块渲染", PLAN["task"]), ("俯视状态示意图", "")):
                with self.subTest(view=view):
                    other = AdaptiveLoop(GAME, MODEL, "[resume=mc] 寻找树木", "minecraft", "agent-v1:game")
                    p = other.planner
                    p.stages.bind(p, dict(view=view))
                    self.assertEqual(p.task, expected)
                    self.assertEqual(p.version, loop.planner.version)
                    if not expected:
                        self.assertEqual((p.progress, p.evidence), ([], ""))

    @patch("qwen_planner.ask", return_value=PLAN)
    def test_feedback_and_revision(self, ask):
        loop = AdaptiveLoop(GAME, MODEL, "获得高分", "web")
        decision = loop.observe(self.frame, {"hud":"SCORE 0"}, [])
        self.assertEqual(decision.version, 1)
        row = dict(decision.metadata(), commands=[], ignored=["Ctrl"])
        ask.return_value = dict(PLAN, task="选择方形")
        next_step = loop.observe(self.frame, {}, [row])
        self.assertEqual(next_step.version, 2)
        self.assertEqual(next_step.observation["stalled"], 1)
        prompt = ask.call_args.args[0]
        for word in ("获得高分", "SCORE 0", "Ctrl", "分数增加"):
            self.assertIn(word, prompt)
        self.assertNotIn("库存", prompt)

    @patch("qwen_planner.ask", return_value=PLAN)
    def test_native_history(self, ask):
        loop = AdaptiveLoop(GAME, MODEL, "移动", "window")
        decision = loop.observe(self.frame, {}, [])
        row = dict(decision.metadata(), shot=str(self.frame), raw="move", parseOk=True,
                   commands=[{"tool":"mouse_move"}])
        second = self.folder / "1.png"
        second.write_bytes(b"next frame")
        self.assertEqual(loop.observe(second, {}, [row]).history, ["move"])
        for overrides in (dict(taskVersion=0), dict(ignored=["LB"]), dict(native=False), dict(commands=[])):
            self.assertEqual(loop.observe(second, {}, [dict(row, **overrides)]).history, [])
        self.assertFalse(loop.observe(self.frame, {}, [row]).history)

    @patch("qwen_planner.ask", side_effect=[PLAN, TimeoutError()])
    @patch("web_agent.browser_step")
    def test_failure_never_replays_click(self, step, ask):
        def observe(space, request, env):
            Path(request["frame"]).write_bytes(b"same frame")
            return dict(cursor=[20,20], applied=["LB"], hud="POINTS 1", ignored=[])
        step.side_effect = observe
        with patch('models.decide',return_value=dict(action=dict(keys_33ms=[['LB']]))) as actor:
            with self.assertRaises(RuntimeError):
                play(GAME, "https://example.org", 3, "", "test", {}, self.folder)
        actor.assert_called_once()
        self.assertEqual(step.call_count, 2)
        self.assertEqual(step.call_args.args[1]["action"]["keys_33ms"], [['LB']])

    @patch("qwen_planner.ask", return_value=dict(PLAN,control="click 200 450"))
    @patch("web_agent.browser_step")
    def test_planner_cannot_inject_click(self, step, ask):
        def observe(space, request, env):
            Path(request["frame"]).write_bytes(b"unchanged")
            return dict(cursor=[20,20], applied=[], hud="POINTS 1", ignored=[])
        step.side_effect = observe
        with patch("models.decide",return_value=dict(action={})) as actor:
            play(GAME, "https://example.org", 1, "", "test", {}, self.folder)
        actor.assert_called_once()
        self.assertEqual(step.call_args.args[1]["action"],{})
