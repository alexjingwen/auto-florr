"""Public checks use only summary data."""

import csv, json, unittest
from pathlib import Path
from collections import defaultdict
from plan46 import request, valid

HERE = Path(__file__).resolve().parent / "results"


def rows(name):
    with (HERE / (name + ".csv")).open() as f:
        return list(csv.DictReader(f))


class Report(unittest.TestCase):
    def test_browser(self):
        data = rows("browser")
        self.assertEqual(
            len(set((r["batch"], r["model"], r["game"]) for r in data)), 96
        )
        for r in data:
            self.assertEqual(
                sum(int(r[k]) for k in ("score", "empty", "other", "invalid")), 4
            )
            self.assertEqual(
                sum(int(r[k]) for k in ("wait", "misfire", "invalid_wait")), 2
            )

    def test_coverage(self):
        data = json.loads((HERE / "probe.json").read_text())
        self.assertEqual(len(data), 10)
        self.assertEqual(set(data), {r["model"] for r in rows("directions")})
        self.assertEqual(set(data), {r["model"] for r in rows("mc_replay")})
        for counts in data.values():
            self.assertEqual(sum(v for k, v in counts.items() if k.endswith("_n")), 608)
        for tag in data:
            xs = [r for r in rows("mc_replay") if r["model"] == tag]
            self.assertEqual(sum(int(r["packets"]) for r in xs), 183)
            self.assertEqual(sum(int(r["dirt_press_reference"]) for r in xs), 8)
        florr = list(map(json.loads, (HERE / "florr.jsonl").read_text().splitlines()))
        self.assertEqual(len(florr), 30)
        for r in florr:
            self.assertEqual(
                r.get("hit", 0) + r.get("other", 0) + r.get("empty", 0), 45
            )
            self.assertEqual(r.get("misfire", 0) + r.get("wait", 0), 55)

    def test_autoplay(self):
        runs = defaultdict(set)
        for r in rows("autoplay"):
            runs[r["run"]].add(r["game"])
            self.assertLessEqual(int(r["sent"]) + int(r["empty"]), int(r["n"]))
            if r["game"] == "runner":
                self.assertEqual(int(r["gain"]), 0)
        self.assertGreaterEqual(len(runs), 3)
        for games in runs.values():
            self.assertEqual(len(games), 5)

    def test_plan(self):
        self.assertFalse(valid("点第四行第二列"))
        self.assertFalse(valid("点击 (123,456)"))
        self.assertFalse(valid("思考过程：先看画面"))
        proposals = iter(["", "按右方向键"])
        q = request(lambda h: dict(answer=next(proposals), seconds=0.5), "")
        self.assertEqual(q["answer"], "按右方向键")
        self.assertEqual(q["seconds"], 1.0)
        self.assertEqual(len(q["retries"]), 1)
        with self.assertRaises(ValueError):
            request(lambda h: dict(answer="", seconds=0.5), "")


if __name__ == "__main__":
    unittest.main()
