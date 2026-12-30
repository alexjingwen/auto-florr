"""Runtime selection tests. No network, game, or weights needed."""

import unittest
from unittest.mock import patch
import tempfile
from pathlib import Path
import team_runtime as runtime
import team_vision
import team_web


class Routing(unittest.TestCase):
    def setUp(self):
        token = runtime._active.set(
            {"A": dict(port=30001, pid=87, action44=True, steering=True)}
        )
        self.addCleanup(runtime._active.reset, token)
        lock = patch.object(runtime, "listener", return_value=87)
        lock.start()
        self.addCleanup(lock.stop)
        request = patch.object(
            runtime.models, "decide_mlx", return_value={"action": None}
        )
        self.request = request.start()
        self.addCleanup(request.stop)

    def test_ordinary_goal(self):
        result = team_vision.predict(
            "A", "screen.png", {"task": "play", "text": "向后退"}
        )
        self.assertIsNone(result["action"])
        self.request.assert_called_once()
        self.assertEqual(self.request.call_args.args[1], "向后退")
        self.assertEqual(self.request.call_args.kwargs["mode"], "Action44")

    def test_old_modes(self):
        runtime.infer("A", "frame.png", "确定", button=True)
        self.assertEqual(self.request.call_args.kwargs["mode"], "Button226")
        runtime.infer("A", "frame.png", "观察", steering={"retry": True})
        self.assertEqual(self.request.call_args.kwargs["mode"], "Steering")
        runtime.infer("A", "frame.png", "观察", sampling=0.7)
        self.assertEqual(self.request.call_args.kwargs["mode"], "Instant")

    def test_no_target_or_memory_sent(self):
        import numpy as np, cv2

        with tempfile.TemporaryDirectory() as d:
            raw = Path(d) / "screen.png"
            cv2.imwrite(str(raw), np.full((128, 128, 3), 120, np.uint8))
            team_web.actor_step(
                "A",
                str(raw),
                dict(task="play", text="选择目标"),
                {"cursor": [27, 68]},
                None,
                None,
                object(),
            )
            paths, prompt = self.request.call_args.args
            self.assertEqual(
                paths,
                [str(raw.resolve()), str(raw.resolve().with_suffix(".pointer.png"))],
            )
            self.assertEqual(prompt, "选择目标")
            self.assertEqual(self.request.call_args.kwargs["mode"], "Action44")

    def test_wait(self):
        team_vision.predict("A", "screen.png", dict(task="wait", text="等待"))
        self.request.assert_not_called()

    def test_bad_pair(self):
        with self.assertRaises(ValueError):
            runtime.infer("A", "missing.png", "操作", raw_frame="wrong.png")
        self.request.assert_not_called()

    def test_rollback(self):
        with patch.dict("os.environ", {"AUTOPLAY_GENERAL44": "0"}):
            self.assertFalse(runtime.action44_enabled())
