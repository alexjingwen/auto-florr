"""Florr 规划与执行边界，使用模拟画面、模型输出和页面回执。"""
import os
import sys
import unittest
from unittest.mock import MagicMock, Mock, patch

import florr_actor
import team_plan


def play(intent, **extra):
    return dict(task="play", intent=intent, text="避开左侧敌人的攻击", focus="wide", **extra)


class FlorrIntentTests(unittest.TestCase):
    def setUp(self):
        cv = MagicMock()
        cv.imread.return_value.shape = (480, 640, 3)
        for setting in (patch.dict(os.environ, AUTOPLAY_QWEN="1"),
                        patch.dict(sys.modules, cv2=cv),
                        patch("team_plan.planner_image", return_value="frame"),
                        patch("team_runtime.check_memory"), patch("florr_actor.log"),
                        patch("florr_actor.scene_change", return_value=None)):
            setting.start()
            self.addCleanup(setting.stop)
        self.capture = Mock()
        self.move = Mock(side_effect=lambda actions, sizes: {
            k: dict(sent=True, cursor=[320, 240]) for k in actions})

    def plan(self, roles, strategy="solo", recent=()):
        reply = dict(strategy=strategy, roles=roles, guide=0, brief="确认当前画面")
        with patch("qwen_planner.send_plan", return_value=reply) as send:
            result = team_plan.live_decision(dict.fromkeys(roles, "frame"), {}, dict(recent=recent))
        self.schema = send.call_args.args[0]["response_format"]["json_schema"]["schema"]
        return result

    def turn(self, plan, actions, state="playing"):
        frames = dict.fromkeys(plan["roles"], "arena")
        self.live = Mock(pending={}, feedback={}, pointers={}, plans=1,
                         receipts={k: dict(dx=5, dy=0, keys=[]) for k in frames},
                         stats={k: dict(calls=0, moves=0, attacks=0) for k in frames})
        self.capture.return_value = frames
        with patch("florr_status.classify", return_value=state), patch("team_runtime.infer") as infer:
            self.infer = infer
            infer.side_effect = lambda k, *a, **kw: dict(action=actions[k])
            return florr_actor.turn(self.live, frames, plan, self.capture, self.move)

    def test_validate_only_the_affected_player_and_keep_intent_vocabulary(self):
        roles = dict(A=play("fight"), B=play("attack"), C=dict(task="play", text="观察"))
        plan = self.plan(roles, "hunt")
        self.assertEqual(plan["strategy"], "solo")
        self.assertEqual([r["task"] for r in plan["roles"].values()], ["play", "wait", "wait"])
        schema = self.schema["properties"]["roles"]["properties"]["A"]
        self.assertIn("intent", schema["required"])
        self.assertEqual(schema["properties"]["intent"]["enum"], ["travel", "fight", "escape", "other"])
        self.assertEqual(self.plan(dict(A=play(None)))["strategy"], "hold")

    def test_hold_blocks_even_a_conflicting_plan_before_inference(self):
        roles = dict(A=play("fight"), B=dict(task="recover", text="继续", intent="other"))
        plan = self.plan(roles, "hold")
        self.assertTrue(all(r["task"] == "wait" for r in plan["roles"].values()))
        report = self.turn(dict(plan, roles=roles), {})
        self.assertEqual(report["roles"], {"A": "wait", "B": "wait"})
        self.infer.assert_not_called()
        self.capture.assert_not_called()
        self.move.assert_not_called()

    def test_reject_entire_attack_packet_without_explicit_combat(self):
        blocked = [play("travel"), play("escape"), play("other"), play("invalid"),
                   play("fight", reposition=True), dict(task="play", text="攻击")]
        for role in blocked:
            for key in ("LB", "Space"):
                with self.subTest(role=role, key=key):
                    plan = dict(roles={"A": role}, strategy="solo", brief="测试")
                    action = dict(mouse=dict(dx=8), keys_33ms=[[], [key], []])
                    report = self.turn(plan, {"A": action})
                    self.move.assert_not_called()
                    self.assertIn("不允许攻击", report["inputs"]["A"])
                    stats = self.live.stats["A"]
                    self.assertEqual((stats["moves"], stats["attacks"], stats["idle"]), (0, 0, True))

    def test_reposition_overrides_stalled_fight(self):
        stuck = dict(roles=dict(A="play"), score=dict(A=5), terrainChange=dict(A=.01))
        plan = self.plan(dict(A=play("fight")), recent=[stuck]*3)
        self.assertEqual(plan["roles"]["A"]["intent"], "escape")
        self.assertTrue(plan["roles"]["A"]["reposition"])
        self.turn(plan, {"A": dict(keys_33ms=[["Space"]])})
        self.move.assert_not_called()

    def test_travel_and_explicit_combat_remain_independent(self):
        plan = self.plan(dict(A=play("travel"), B=play("fight"), C=play("escape")), "hunt")
        self.turn(plan, dict(A=dict(mouse=dict(dx=9, dy=2)), B=dict(keys_33ms=[["Space"], []]),
                             C=dict(keys_33ms=[["LB"]])))
        self.move.assert_called_once()
        sent = self.move.call_args.args[0]
        self.assertEqual(set(sent), {"A", "B"})
        self.assertEqual(sent["A"], dict(dx=9, dy=2, keys=[], cursor=[320, 240]))
        self.assertEqual(sent["B"]["keys"], [["Space"], []])
        self.assertEqual([self.live.stats[k]["attacks"] for k in "ABC"], [0, 1, 0])

    def test_menu_confirmation_is_not_an_attack(self):
        plan = self.plan(dict(A=dict(task="recover", text="继续", intent="other")))
        with patch("florr_actor.named_control", return_value=("继续", 270, 220, 100, 40)) as control:
            self.turn(plan, {"A": dict(keys_33ms=[["LB"], []])}, state="unknown")
        self.assertEqual(control.call_count, 2)
        self.assertTrue(self.move.call_args.args[0]["A"]["clickOnly"])
        self.assertEqual(self.live.stats["A"]["attacks"], 0)
