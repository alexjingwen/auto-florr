"""Offline checks. No browser, network calls, or game inputs."""

import os
import time
import tempfile
import unittest
import json
from pathlib import Path
from unittest.mock import patch
import cv2
import numpy as np
import trial50
from confirm50 import check
from context50 import PanelMatcher, neighbors
from evidence50 import prefer
from combat50 import vectors, relative
from explore50 import reward_moves
from records49 import read, T
from policy49 import load_model, act
from vision49 import regions, describe

X = Path(os.environ["X"])


class TrialTests(unittest.TestCase):
    def test_expired_session(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "session.json"
            with patch.object(trial50, "SETTING", f):
                self.assertFalse(trial50.settings())
                for v in ["{}", '{"until":99}', '["a"]', "invalid"]:
                    f.write_text(v)
                    self.assertFalse(trial50.settings())
                cfg = dict(
                    until=time.time() + 10, dir=d, weights=d, code=d, phase="observe"
                )
                f.write_text(json.dumps(cfg))
                self.assertEqual(trial50.settings(), cfg)

    def test_talent_checks(self):
        a = dict(balance=9, cost=2)
        d = dict(
            **a,
            decision="学习",
            state="未学习",
            connected="是",
            same="是",
            title="节点",
            hint="长按以升级",
        )
        b = dict(**a, state="可学习", title="节点", hint="长按以升级")
        self.assertTrue(check(a, d, b))
        for bad in [
            dict(balance=7),
            dict(cost=3),
            dict(title="其他"),
            dict(hint="长按以取消"),
            dict(state="已学习"),
            dict(state="未知"),
        ]:
            self.assertFalse(check(a, d, dict(b, **bad)))
        self.assertFalse(check(a, dict(d, same="否"), b))
        self.assertFalse(check(a, dict(d, connected="否"), b))

    def test_stance_bonus_does_not_send_a_key(self):
        import combat50

        goal = dict(intent="fight", sighting=True, text="目标已出现")
        scene = np.zeros((80, 120, 3), dtype=np.uint8)
        idle = dict(mouse=dict(dx=0, dy=0, wheel=0), keys_33ms=[[] for _ in range(6)])
        result = dict(action=idle, diagnostics={"selected": False})
        with (
            patch.object(combat50, "settings", return_value=dict(phase="engage")),
            patch.object(combat50, "record"),
            patch.object(combat50.team_runtime, "infer", return_value=result) as reader,
        ):
            for role in [
                goal,
                dict(goal, urgent=True),
                dict(goal, sighting=False),
                dict(goal, intent="travel"),
            ]:
                output = combat50.infer(
                    "test", "unused", scene, [60, 40], role, {}, None
                )
                self.assertEqual(output["action"], idle)
                choices = reader.call_args.kwargs["steering"]["buttons"]
                self.assertEqual(None in choices, role != goal)

    @unittest.skipUnless(
        (X / "post/events.jsonl").exists(), "requires post-reconnect frames"
    )
    def test_telemetry_and_pooled_presence(self):
        from team_live import experience_width

        events = read(X / "post/events.jsonl")
        spike = next(v for v in events if v["op"] == "battle" and v["xp"] > 100)
        frame = cv2.imread(str(X / "post/frames" / spike["file"]))
        self.assertEqual(experience_width(frame), 27)
        model = PanelMatcher(X, pooled=True)
        for group in ("battle", "unseenBag"):
            probes = [v for v in events if v["op"] == group]
            self.assertTrue(probes)
            for e in probes:
                im = cv2.imread(str(X / "post/frames" / e["file"]))
                boxes = regions(im)
                xy, rgb, _ = describe(im, np.empty((0, 3), "f"), boxes=boxes)
                found = model.locate(im, boxes, xy, rgb, sorted(set(model.labels)))
                self.assertEqual(
                    sum(p is not None for p in found.values()),
                    18 if group == "unseenBag" else 0,
                )

    def test_motion(self):
        _, gate, meta = load_model(T / "v6", 4)
        gate.load_weights(str(X / "motion50.safetensors"))
        for d in (0, 1, 3, 5, 20, 180, 780):
            out = act(gate, meta, {"s": [d, 0]}, [0, 0], "s", "s")
            self.assertEqual(out["keys"], [["LB"]] + [[]] * 5)
            for p in ({"s": [d, 0]}, {"t": [d, 0]}, {}):
                out = act(gate, meta, p, [0, 0], "s", "t")
                self.assertFalse(out["dx"] or out["dy"] or any(out["keys"]))

    def test_relative_frame(self):
        for height in (500, 900):
            v = vectors(height)
            self.assertEqual(len(v), 17)
            for dx, dy in v:
                self.assertIn([-dx, -dy], v)
                a = dict(mouse=dict(dx=dx, dy=dy), keys_33ms=[["LB"]] * 6)
                b = relative(a, (height, 1200, 3), [33, 44])
                self.assertEqual(b["keys_33ms"], a["keys_33ms"])
                self.assertEqual(b["mouse"]["dx"], 600 + dx - 33 if dx or dy else 0)
            self.assertEqual(prefer(v, "不确定"), v)
            stats = {"_motion50": v[1]}
            self.assertNotIn(v[1], reward_moves(v[1:], 0, stats, False))
            self.assertIn(v[1], reward_moves(v[1:], 0.5, stats, False))

    def test_context_translation(self):
        rng = np.random.default_rng(42)
        boxes = rng.uniform(1, 100, (16, 5))
        logits = rng.normal(size=16)
        np.testing.assert_allclose(
            neighbors(boxes, logits), neighbors(boxes + [510, 64, 0, 0, 0], logits)
        )

    def test_unavailable(self):
        model = PanelMatcher(X)
        e = next(
            e
            for e in read(X / "events.jsonl")
            if e["op"] == "battle" and e["phase"] == "explore"
        )
        im = cv2.imread(str(X / "frames" / e["file"]))
        boxes = regions(im)
        xy, rgb, _ = describe(im, np.empty((0, 3), "f"), boxes=boxes)
        self.assertFalse(
            any(
                model.locate(
                    im, boxes, xy, rgb, [*set(model.labels), "unseen"]
                ).values()
            )
        )


if __name__ == "__main__":
    unittest.main()
