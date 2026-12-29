import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from adaptive_loop import AdaptiveLoop
from web_agent import grounded_action, play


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
        actor.assert_not_called()
        self.assertEqual(step.call_args.args[1]["action"],{})
