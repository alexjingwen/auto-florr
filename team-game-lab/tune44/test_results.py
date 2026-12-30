"""Public report invariants, independent of any game client or private training data."""

from pathlib import Path
import csv, unittest
from collections import defaultdict, Counter


def table(name):
    with (Path(__file__).parent / "results" / (name + ".csv")).open() as f:
        return list(csv.DictReader(f))


class Check44(unittest.TestCase):
    def test_browser(self):
        grouped = defaultdict(Counter)
        rows = table("games")
        self.assertEqual(len({(r["group"], r["model"], r["game"]) for r in rows}), 96)
        for r in rows:
            self.assertEqual(
                sum(int(r[k]) for k in ("score", "empty", "other", "invalid")), 4
            )
            self.assertEqual(
                sum(int(r[k]) for k in ("wait", "misfire", "invalid_wait")), 2
            )
            grouped[r["group"], r["model"]].update(
                {k: int(r[k]) for k in ("score", "empty", "misfire")}
            )
        self.assertEqual(len(grouped), 12)
        self.assertEqual(
            grouped["confirm", "transfer43"], Counter(score=21, empty=4, misfire=2)
        )
        self.assertEqual(
            grouped["confirm", "replay44+local"], Counter(score=29, empty=2, misfire=0)
        )

    def test_shift(self):
        rows = table("florr_replay")
        self.assertEqual(len(rows), 24)
        for r in rows:
            self.assertEqual(sum(int(r[k]) for k in ("hit", "empty", "other")), 45)
            self.assertEqual(int(r["wait"]) + int(r["misfire"]), 55)
        for name, expected in [("transfer43", (86, 71)), ("replay44+local", (89, 1))]:
            shifted = [
                r
                for r in rows
                if r["batch"] == "check" and r["scale"] != "1.0" and r["model"] == name
            ]
            self.assertEqual(
                tuple(sum(int(r[k]) for r in shifted) for k in ("hit", "misfire")),
                expected,
            )

    def test_preferences(self):
        rows = table("mc_replay")
        for model, expected in [
            ("transfer43", (69, 0, 0)),
            ("replay44-22", (1, 32, 8)),
            ("replay44-anchor-16", (29, 0, 8)),
        ]:
            subset = [r for r in rows if r["model"] == model]
            self.assertEqual(sum(int(r["packets"]) for r in subset), 183)
            self.assertEqual(
                tuple(
                    sum(int(r[key]) for r in subset)
                    for key in ("empty", "unfocused_lb", "dirt_press_retained")
                ),
                expected,
            )

    def test_inventory(self):
        rows = table("mc")
        self.assertEqual(sum(int(r["packets"]) for r in rows), 183)
        self.assertEqual(sum(int(r["empty"]) for r in rows), 28)
        self.assertEqual(sum(int(r["deaths"]) for r in rows), 0)
        self.assertTrue(all(a["after"] == b["before"] for a, b in zip(rows, rows[1:])))
        self.assertEqual(
            [r["trial"] for r in rows if r["before"] != r["after"]], ["10", "11"]
        )
        self.assertEqual(rows[-1]["after"], "2")
        self.assertEqual(min(float(r["min_health"]) for r in rows), 15)

    def test_models(self):
        rows = table("training")
        self.assertEqual(len(rows), 24)
        self.assertEqual(len(set(r["model"] for r in rows if r["epoch"] == "22")), 6)
        self.assertEqual(
            {r["training_pairs"] for r in rows if r["model"] == "replay44"}, {"9800"}
        )
