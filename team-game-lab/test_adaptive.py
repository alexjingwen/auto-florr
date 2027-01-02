import json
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
        for hud in ("HIGH SCORE 100", "HITS 100", "SCORE 100\nSCORE 0", "SCORE 100 to win"):
            self.assertIsNone(score_acceptance("达到100分", hud)["complete"])
        self.assertTrue(score_acceptance("目标：100分", "得分：101分")["complete"])
        self.assertTrue(score_acceptance("得分至少100分", "TIME 5  SCORE 102")["complete"])
        self.assertFalse(score_acceptance("100分", "SCORE: 0 remaining time 119")["complete"])

    @patch.dict(os.environ, AUTOPLAY_RESEARCH="0")
    @patch("models.decide", return_value=dict(action={}))
    @patch("web_agent.browser_step")
    def test_unverified_done_does_not_act_or_advance(self, step, actor):
        def observe(space, request, env):
            Path(request["frame"]).write_bytes(b"frame")
            return dict(cursor=[20,20], applied=[], hud="SCORE: 0 TIME: 119", ignored=[])
        step.side_effect = observe
        replies = [dict(PLAN, stage="start", control="done"),
                   dict(PLAN, stage="advance", control="done", task="下一关"),
                   dict(PLAN, control="wait"), PLAN]
        with patch("qwen_planner.CACHE", self.folder), patch("qwen_planner.ask", side_effect=replies) as ask:
            summary = play(GAME, "https://example.org", 4, "达到100分", "test", {}, self.folder)
        self.assertEqual((summary["stopped"],summary["nativeSteps"]), ("steps",1))
        self.assertIn('"complete":false', ask.call_args_list[0].args[0])
        self.assertEqual(step.call_count, 5)
        self.assertEqual([r.args[1]["action"] for r in step.call_args_list[1:4]], [{},{},{}])
        checkpoint = next((self.folder / "progress" / "sessions").glob("*.json"))
        events = json.loads(checkpoint.read_text())["events"]
        self.assertEqual([e["control"] for e in events], ["wait","wait","wait","native"])
        self.assertEqual((events[1]["stage"],events[1]["task"]), ("continue",PLAN["task"]))
        actor.assert_called_once()

    @patch.dict(os.environ, AUTOPLAY_RESEARCH="0")
    @patch("qwen_planner.ask", return_value=PLAN)
    @patch("models.decide", return_value=dict(action={}))
    @patch("web_agent.browser_step")
    def test_check_first_and_last_frame_and_ignore_rules(self, step, actor, ask):
        def observe(space, request, env):
            Path(request["frame"]).write_bytes(b"frame")
            return dict(cursor=[20,20], applied=[], ignored=[], hud=next(frames))
        step.side_effect = observe
        active = "SCORE 0\n规则：计时结束后显示 Game Over"
        for hud, outcome in [("SCORE 100","得分目标已达成"), ("SCORE 20\nGAME OVER","GAME OVER"),
                             ("BOOM — 踩到雷了","BOOM — 踩到雷了"), ("TIME 0 \u00a0 SCORE 2","TIME UP")]:
            game = dict(GAME, id="target") if outcome == "TIME UP" else GAME
            for moves in (0, 1):
                with self.subTest(hud=hud, moves=moves), patch("qwen_planner.CACHE",self.folder):
                    frames = iter([active]*moves + [hud])
                    actor.reset_mock()
                    ask.reset_mock()
                    summary = play(game,"https://example.org",1,"达到100分","test",{},self.folder)
                    self.assertEqual(summary["stopped"], outcome)
                    self.assertEqual((actor.call_count,ask.call_count),(moves,moves))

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
