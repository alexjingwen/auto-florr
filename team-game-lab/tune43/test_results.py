"""Reconcile the published aggregate tables independently of the private examples."""

import csv, unittest, re
from pathlib import Path
from collections import Counter

HERE = Path(__file__).resolve().parent


def read(name):
    with (HERE / "results" / (name + ".csv")).open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


class ReportTests(unittest.TestCase):
    def test_denominators(self):
        for name, n, a, w in [
            ("games43", 9, 42, 14),
            ("sequence43", 3, 32, 16),
            ("confirm43", 2, 32, 16),
        ]:
            data = read(name)
            totals = [r for r in data if r["game"] == "total"]
            self.assertEqual(len(totals), n)
            for row in totals:
                self.assertEqual(int(row["active"]), a)
                self.assertEqual(int(row["inactive"]), w)
                self.assertEqual(
                    sum(
                        int(row[k])
                        for k in ("score", "progress", "idle", "other", "invalid")
                    ),
                    a,
                )
                self.assertEqual(
                    sum(
                        int(row[k]) for k in ("correct_wait", "misfire", "wait_invalid")
                    ),
                    w,
                )
                parts = [
                    r
                    for r in data
                    if r["game"] != "total" and r["model"] == row["model"]
                ]
                for k, v in row.items():
                    if k not in ("game", "model"):
                        self.assertEqual(sum(int(r[k]) for r in parts), int(v))

    def test_development(self):
        for r in read("dev43"):
            if r["group"] != "total":
                continue
            self.assertEqual(
                sum(int(r[k]) for k in ("ok", "idle", "other", "invalid")), 144
            )
            self.assertEqual(sum(int(r[k]) for k in ("wait", "misfire")), 31)

    def test_checkpoints(self):
        self.assertEqual(len(set(r["tag"] for r in read("sweep35"))), 69)
        for name, count, epochs in [("epochs43", 4, 24), ("packets43", 2, 32)]:
            runs = Counter(r["tag"] for r in read(name))
            self.assertEqual(len(runs), count)
            self.assertEqual(set(runs.values()), {epochs})

    def test_links(self):
        for p in (HERE / "README.md", HERE.parent / "TRAINING_RESULTS.md"):
            for ref in re.findall(r"\]\(([^)]+)\)", p.read_text()):
                self.assertTrue((p.parent / ref).is_file(), ref)
