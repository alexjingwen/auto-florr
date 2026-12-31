"""No inference server or original weights required."""

import unittest
from unittest.mock import patch
import json
from pathlib import Path
import numpy as np
import replay53
import features53


class Experiment(unittest.TestCase):
    def test_rewards(self):
        with patch("numpy.load", return_value=np.zeros((4, 2048))):
            import grpo53 as g
        g.validate_rewards(g.reward_map)
        for col in range(1, 5):
            wrong = g.reward_map["idle"].copy()
            wrong[col] *= -1
            with self.assertRaises(ValueError):
                g.validate_rewards({"idle": wrong})
        for name in ["effect", "idle"]:
            w = np.asarray(g.reward_map[name])
            self.assertLess(np.eye(5)[3] @ w, 0)
            self.assertGreater(np.eye(5)[0] @ w, 0)
        data = json.loads(Path("balanced.json").read_text())
        sets = {
            split: {r["group"] for r in data if r["split"] == split}
            for split in ("train", "dev", "test")
        }
        self.assertTrue(
            all(not sets[x] & sets[y] for x in sets for y in sets if x != y)
        )
        self.assertEqual(len([r for r in data if r["split"] == "train"]), 85)

    def test_contexts(self):
        a = json.loads(
            (Path(__file__).resolve().parents[1] / "results" / "plans.json").read_text()
        )
        cases = {c["id"]: c for c in replay53.cases()}
        self.assertEqual(len({(v["arm"], v["id"]) for v in a}), 240)
        for r in a:
            with patch.object(replay53, "generate", return_value=r["plan"]) as model:
                result = replay53.query(cases[r["id"]], r["arm"])
                self.assertEqual(r["provided"], result["provided"])
                self.assertEqual(r["rank"], result["rank"])
                data = json.loads(model.call_args.args[0]["messages"][1]["content"])
                self.assertNotIn("grades", data)
                self.assertNotIn("ref", data)
        for r in json.loads(Path("balanced.json").read_text()):
            with patch.object(features53, "render", side_effect=lambda a, b: b):
                prompt, order = features53.prep(r, "fixed")
            self.assertEqual(sorted(order), list(range(4)))
            self.assertNotIn("grades", json.loads(prompt))


if __name__ == "__main__":
    unittest.main()
