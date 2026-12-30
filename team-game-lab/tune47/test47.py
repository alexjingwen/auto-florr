import csv, json, unittest
from pathlib import Path
from collections import Counter, defaultdict

P = Path(__file__).resolve().parent / "results"


def rows(name):
    with (P / (name + ".csv")).open() as f:
        return list(csv.DictReader(f))


class Check(unittest.TestCase):
    def test_coverage(self):
        c = json.loads((P / "coverage.json").read_text())
        self.assertEqual(len(c), 20)
        self.assertTrue(all(x["n"] > 0 for x in c))
        self.assertEqual(sum(r["n"] for r in c), 275)
        self.assertEqual(sum(int(r["n"]) for r in rows("sources")), 275)

    def test_replay(self):
        data = json.loads((P / "probe.json").read_text())
        ref = json.loads((P / "mc47.json").read_text())
        self.assertEqual(len(data), 17)
        self.assertEqual(set(ref), set(data))
        self.assertEqual(set(data), {r["model"] for r in rows("heldout")})
        self.assertEqual(set(data), {r["model"] for r in rows("directions")})
        self.assertEqual(len(rows("mc_replay")), 17 * 14)
        tests = list(map(json.loads, (P / "florr.jsonl").read_text().splitlines()))
        self.assertEqual(len(tests), 17 * 3)
        for r in tests:
            self.assertEqual(sum(r.get(k, 0) for k in ["hit", "empty", "other"]), 45)
            self.assertEqual(r.get("misfire", 0) + r["wait"], 55)
        self.assertEqual(sum(int(r["both"]) for r in rows("history")), 108)

    def test_trials(self):
        a = rows("mc")
        self.assertEqual(len(a), 8)
        self.assertEqual(sum(int(x["n"]) for x in a), 114)
        for r in a:
            self.assertEqual(
                int(r["raw_idle"]), int(r["release"]) + int(r["server_idle"])
            )

    def test_browser(self):
        agg = defaultdict(Counter)
        for r in rows("browser"):
            c = Counter(
                {
                    k: int(r[k])
                    for k in ["score", "other", "empty", "invalid", "wait", "misfire"]
                }
            )
            self.assertEqual(sum(c.values()), int(r["tasks"]))
            agg[r["batch"], r["model"]].update(c)
        self.assertEqual(len(agg), 11)
        for (name, tag), c in agg.items():
            self.assertEqual(
                sum(c.values()),
                {
                    "team": 88,
                    "pair": 48,
                    "feedback": 24,
                    "final": 48,
                    "clarify": 24,
                    "longer": 24,
                    "observe": 24,
                }[name],
            )
            if name == "team":
                self.assertEqual(c["score"], 72)


if __name__ == "__main__":
    unittest.main()
