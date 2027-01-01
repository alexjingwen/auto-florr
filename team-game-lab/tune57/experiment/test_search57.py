import os, json, unittest
from pathlib import Path
import retrieve56 as p


class Search(unittest.TestCase):
    def test_generic(self):
        self.assertEqual(
            p.reorder(["risk", "b", "task"], {"b": 0.1, "new": 0.4}, 5),
            ["risk", "new", "task"],
        )
        self.assertEqual(
            p.reorder(["risk", "b"], {"b": 0.1, "new": 0.2}, 5), ["risk", "b"]
        )
        self.assertEqual(p.reorder(["x"], {}, 5), ["x"])

    def test_coverage(self):
        self.assertEqual(p.coverage("使用钢刀", ["钢刀", "钢刀", "刀"]), 0.5)
        self.assertEqual(p.coverage("", []), 0)

    def test_recorded(self):
        root = Path(os.environ["PUB"]) / "tune56"
        old = json.loads((root / "results/inventory_rank.json").read_text())
        from collections import Counter

        for k, sub in zip("ABCD", ["results", "effects", "recovery", "context"]):
            hits = Counter()
            for g in json.loads((root / sub / "candidate_groups.json").read_text()):
                result = p.reorder(g["nodes"], dict(g["candidates"]), 5)
                hits.update({c: g["count"] for c in result})
            self.assertEqual(dict(hits), old[k]["variants"]["5"]["hits"])


if __name__ == "__main__":
    unittest.main()
