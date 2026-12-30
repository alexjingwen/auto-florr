"""Public regression checks. No model weights, user frames, keys or network required."""

import csv
import json
import unittest
from collections import Counter
from pathlib import Path

R = Path(__file__).resolve().parent / "results"


def rows(name):
    with (R / (name + ".csv")).open() as f:
        return list(csv.DictReader(f))


def read(name):
    return json.loads((R / (name + ".json")).read_text())


class Tests(unittest.TestCase):
    def test_sweep(self):
        ck = rows("checkpoints")
        self.assertEqual(len(ck), 24)
        new = {r["model"] for r in ck if r["model"].startswith("replay44-48-")}
        expected = {
            "replay44-48-" + method + str(i)
            for method in "bhlpm"
            for i in ([20, 40, 60, 80] if method == "m" else [8, 24, 48, 64])
        }
        self.assertEqual(new, expected)
        curve = rows("learning")
        self.assertEqual(len(curve), 16)
        self.assertTrue(
            all(
                0 <= float(r["loss"]) and 0 < float(r["peak_gib"]) < 1.37 for r in curve
            )
        )
        self.assertEqual(len({r["model"] for r in curve}), 16)
        self.assertEqual([int(r["projected"]) for r in curve if r["projected"]][-1], 41)

    def test_repeat(self):
        refit = read("refit")
        self.assertEqual(len(refit), 16)
        self.assertEqual(
            {r["model"] for r in refit}, {r["model"] for r in rows("learning")}
        )
        self.assertTrue(all(r["max_abs"] == 0 for r in refit))

    def test_metrics(self):
        old = rows("mc_replay")
        florr = list(map(json.loads, (R / "florr.jsonl").read_text().splitlines()))
        probe = read("probe")
        for r in rows("checkpoints"):
            k = r["model"]
            self.assertEqual(
                sum(probe[k][m] for m in ["tap", "arrow", "hold", "wait"]),
                int(r["commands"]),
            )
            self.assertEqual(
                sum(probe[k][m + "_n"] for m in ["tap", "arrow", "hold", "wait"]), 608
            )
            f = [v for v in florr if v["model"] == k]
            self.assertEqual({q["scale"] for q in f}, {0.81, 1.0, 1.23})
            self.assertEqual(sum(q["hit"] for q in f), int(r["florr_hit"]))
            self.assertEqual(sum(q["wait"] for q in f), int(r["florr_idle"]))
            trials = [v for v in old if v["model"] == k]
            self.assertEqual(len(trials), 14)
            self.assertEqual(sum(int(v["packets"]) for v in trials), 183)
            for raw, metric in [
                ("empty", "mc_empty"),
                ("unfocused_lb", "mc_unfocused"),
                ("dirt_press_retained", "mc_retained"),
            ]:
                self.assertEqual(sum(int(v[raw]) for v in trials), int(r[metric]))

    def test_browser(self):
        data = rows("browser")
        totals = [r for r in data if r["game"] == "all"]
        self.assertEqual(
            Counter(r["batch"] for r in totals), {"paired": 3, "validation": 5}
        )
        for r in totals:
            group = [
                v
                for v in data
                if v["batch"] == r["batch"]
                and v["model"] == r["model"]
                and v["game"] != "all"
            ]
            self.assertEqual(len(group), 8)
            self.assertEqual((int(r["actions"]), int(r["wait"])), (32, 16))
            for k in (
                "scored",
                "steps",
                "idle",
                "actions",
                "wait",
                "invalid",
                "misfires",
                "idle_steps",
            ):
                self.assertEqual(sum(int(v[k]) for v in group), int(r[k]))
        for r in rows("times"):
            n = sum(
                int(v["steps"]) + int(v["wait"])
                for v in totals
                if v["batch"] == r["batch"]
            )
            self.assertEqual(n, int(r["observations"]))
            self.assertEqual(n, int(r["calls"]) + int(r["reused"]))

    def test_new_replay(self):
        fresh = rows("fresh")
        self.assertEqual(len(fresh), 24)
        for r in fresh:
            self.assertEqual(int(r["steps"]), 112)
            self.assertEqual(int(r["fit_overlap"]), 0)
            self.assertEqual(int(r["scored_n"]), 54)
            self.assertEqual(int(r["wait_n"]), 32)
            self.assertEqual(int(r["miss_case_active"]), 1)
            self.assertEqual(int(r["miss_case_active"]), 1)
            self.assertEqual(int(r["with_wait_misfire"]), 0)
        self.assertEqual(int(fresh[0]["same"]), 112)

    def test_live_archive(self):
        sample = read("history")
        self.assertEqual(sample["rounds"], 24)
        self.assertEqual(sum(sample["tasks"].values()), 48)
        self.assertEqual(sample["tasks"]["submit"], 11)
        self.assertTrue(sample["installed_a16"])

    def test_growth(self):
        d = read("planner")
        self.assertEqual(
            sum(d[k]["post"] for k in ["growth", "entry", "connection"]), 40
        )
        self.assertEqual(
            sum(d[k]["postOffered"] for k in ["growth", "entry", "connection"]), 0
        )
        self.assertEqual(d["tutorial"]["litWithPoints"], 3)
        self.assertEqual(d["tutorial"]["litWithLearn"], 0)
        self.assertEqual(d["growth"]["matchesButClose"], 5)
        self.assertEqual(d["growth"]["matches"], 7)
        self.assertEqual(d["plans"]["current"]["same"], 1)
        self.assertEqual(d["plans"]["slots"]["same"], 7)

    def test_parity(self):
        self.assertEqual(read("parity"), {"packets": 42, "same": 42})

    def test_endpoint(self):
        reach = read("reach")
        self.assertEqual(len(reach), 5)
        for r in reach.values():
            self.assertEqual(
                (r["trials"], r["available"], r["source"], r["start_in"]), (42, 6, 0, 0)
            )

    def test_planner(self):
        data = rows("prompt")
        self.assertEqual(len(data), 6)
        for r in data:
            self.assertEqual(
                sum(int(r[k]) for k in ["wear", "close", "wait", "error"]), int(r["n"])
            )
            self.assertLessEqual(int(r["same"]), int(r["eligible"]))
        tier = {r["arm"]: int(r["same"]) for r in data if r["batch"] == "florr-tier"}
        self.assertEqual(tier, {"current": 1, "neutral": 6, "slots": 7})
        others = [r for r in data if r["batch"] == "florr-upgrade"]
        self.assertEqual(len(others), 3)
        self.assertEqual(
            {r["arm"]: int(r["same"]) for r in others},
            {"current": 1, "neutral": 0, "slots": 2},
        )
        self.assertEqual(sum(int(r["n"]) for r in data), 51)
        self.assertEqual({int(r["n"]) for r in others}, {10})
        self.assertEqual({int(r["eligible"]) for r in others}, {3})


if __name__ == "__main__":
    unittest.main()
