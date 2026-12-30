"""Contract tests for the original planner with unrestricted in-game actor packets."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import florr_actor
import team_live


class ActorTests(unittest.TestCase):
    def setUp(self):
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("OpenCV required")
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.frame = str(Path(d.name) / "shot.png")
        cv2.imwrite(self.frame, np.zeros((320, 480, 3), dtype=np.uint8))
        self.frames = {"A": self.frame}
        self.live = team_live.Live(Mock(), Mock(), None, "A")
        self.live.pointers = {"A": [173, 109]}
        self.move = Mock(return_value={"A": dict(sent=True, cursor=[190, 105])})
        for item in (
            "team_runtime.check_memory",
            "florr_actor.log",
            "florr_actor.review_sample",
        ):
            patcher = patch(item)
            patcher.start()
            self.addCleanup(patcher.stop)

    def act(self, kind, prompt, answer, states=("playing", "playing")):
        role = dict(task=kind, text=prompt)
        plan = dict(brief="team objective", roles={"A": role}, strategy="solo")
        with (
            patch("florr_status.classify", side_effect=states),
            patch("team_runtime.infer", return_value=answer) as infer,
            patch("team_vision.verified_pointer_action", side_effect=AssertionError),
            patch("florr_actor.steering_choices", side_effect=AssertionError),
        ):
            result = florr_actor.turn(
                self.live, self.frames, plan, lambda: self.frames, self.move
            )
        return infer, result

    def test_arbitrary_displacement_and_keys_survive_unchanged(self):
        reply = dict(
            action=dict(mouse=dict(dx=17, dy=-4, wheel=-1), keys_33ms=[["q", "RB"], []])
        )
        infer, _ = self.act("play", "探索", reply)
        self.assertNotIn("steering", infer.call_args.kwargs)
        self.assertEqual(
            self.move.call_args.args[0]["A"],
            dict(dx=17, dy=-4, cursor=[173, 109], keys=[["q", "RB"], []], wheel=-1),
        )

    def test_no_candidate_geometry_required(self):
        reply = dict(action=dict(mouse=dict(dx=17, dy=-4), keys_33ms=[["LB"], []]))
        with patch("florr_actor.named_control", return_value=None):
            infer, result = self.act(
                "ack", "点击「确定」", reply, ("offline", "offline")
            )
        self.assertEqual(infer.call_args.args[2], "确定")
        self.assertEqual(self.move.call_args.args[0]["A"]["dx"], 17)
        self.assertEqual(result["inputs"]["A"]["cursor"], [190, 105])

    def test_real_wait_not_replaced(self):
        reply = dict(action=dict(mouse=dict(dx=0, dy=0), keys_33ms=[[]] * 6))
        infer, result = self.act("play", "观察", reply)
        infer.assert_called_once()
        self.move.assert_not_called()
        self.assertTrue(self.live.stats["A"]["idle"])

    def test_qwen_wait_and_verification(self):
        for kind, state in [("wait", "playing"), ("ack", "afk")]:
            infer, _ = self.act(kind, "观察", {}, (state,))
            infer.assert_not_called()
            self.move.assert_not_called()

    def test_changed_scene_discards_old_action(self):
        self.act(
            "ack", "确定", dict(action=dict(keys_33ms=[["LB"]])), ("offline", "lobby")
        )
        self.move.assert_not_called()

    def test_repeated_outages_do_not_pause_model(self):
        for _ in range(6):
            self.live.check_screen({"A": "offline"})
        self.assertEqual(self.live.cooldown, 0)
        with self.assertRaises(team_live.ModalWait):
            self.live.check_screen({"A": "afk"})


class GestureTests(unittest.TestCase):
    def setUp(self):
        try:
            import button_actor
            import mlx.core as mx
            import numpy as np
        except ImportError:
            self.skipTest("MLX and OpenCV required")
        self.mx = mx
        self.frame = np.zeros((320, 480, 3), dtype=np.uint8)
        self.actor = button_actor
        self.pointer = Mock(return_value=(mx.zeros((1, 1, 1)), mx.zeros((1, 1, 2))))
        menu = Mock(return_value=mx.array([[0.0, 0.0, 0.0, 1.0]]))
        for item, value in (
            ("button_actor._pointer_heads", (self.pointer, menu, None)),
            ("link_reader.encode", mx.ones((1, 1, 4096))),
            ("link_reader.decode", [(120.0, 140.0, 1.0)]),
            ("localize41.refine", (119.0, 132.0)),
            ("policy38_live.isolate", self.frame),
            ("button_actor.locate", (99.0, 100.0, 0.2)),
        ):
            p = patch(item, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def decode(self, keys, wheel):
        with patch(
            "localize41.decode_gesture", return_value=dict(keys=keys, wheel=wheel)
        ):
            return self.actor.trained_menu(
                None, self.frame, self.frame, "确定", Path(".")
            )[0]

    def test_multislice_output_is_not_replaced_with_click(self):
        keys = [[], ["RB"], ["RB", "q"], [], [], []]
        self.assertEqual(
            self.decode(keys, -1),
            dict(mouse=dict(dx=20, dy=32, wheel=-1), keys_33ms=keys),
        )

    def test_decoder_can_wait_even_with_word_present(self):
        self.assertIsNone(self.decode([[]] * 6, 0))
        self.pointer.assert_not_called()
