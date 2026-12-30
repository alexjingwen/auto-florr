"""Portable checks over aggregate reports and browser scoring, with no private files."""

import csv
import unittest
from pathlib import Path
from score49 import receipt


def table(name):
    with (Path(__file__).parent / "results" / f"{name}.csv").open() as f:
        return list(csv.DictReader(f))


class Receipts(unittest.TestCase):
    def test_drag(self):
        down = ["pointerdown", 11, 16, 0, True]
        move = ["pointermove", 21, 16, -1, True]
        up = ["pointerup", 31, 16, 0, True]
        row = dict(pair=["a", "b"], scale=0.5, offset=[1, 6], invalid=False)
        labels = [("a", 20, 20, 6), ("b", 60, 20, 6)]

        def valid(*events):
            return receipt(dict(row, events=events), labels)["ok"]

        self.assertTrue(valid(down, move, up))
        self.assertFalse(valid(down, up))
        self.assertFalse(valid(down, move))
        self.assertFalse(valid(up, move, down))
        self.assertFalse(valid(down, move, up[:-1] + [False]))
        self.assertFalse(valid(down, move, ["pointerup", 60, 20, 0, True]))
        self.assertFalse(valid(down, ["pointercancel"], up))
        self.assertFalse(valid(down, move, ["pointerup", 34, 16, 0, True]))

    def test_click(self):
        row = dict(
            pair=["a", "a"],
            scale=1,
            offset=[0, 0],
            invalid=False,
            events=[["pointerdown", 5, 5, 0, True], ["pointerup", 4, 4, 0, True]],
        )
        self.assertEqual(receipt(row, [("a", 6, 6, 3)])["ok"], 1)
        row["invalid"] = True
        self.assertEqual(receipt(row, [("a", 6, 6, 3)])["ok"], 0)


class Reports(unittest.TestCase):
    def test_dataset(self):
        d = table("data")
        self.assertEqual(
            [
                sum(int(r["frames"]) for r in d if r["split"] == k)
                for k in ("fit", "test")
            ],
            [316, 140],
        )
        cells = table("checkpoints")
        self.assertEqual(len({(r["arm"], r["epoch"]) for r in cells}), 25)
        self.assertTrue(all(int(r["inventory_pairs"]) == 621 for r in cells))
        for r in table("refit"):
            self.assertEqual(float(r["max_absolute_delta"]), 0.0)

    def test_geometry(self):
        d = table("robust")
        for tag, want in [("0.16", 3116), ("0.3", 3129), ("combined", 3293)]:
            v = [
                r
                for r in d
                if r["tolerance"] == tag
                and r["batch"] == "canvas"
                and r["game"] == "inventory"
            ]
            self.assertEqual(sum(int(r["both"]) for r in v), want)
            self.assertEqual(sum(int(r["pairs"]) for r in v), 4968)
        row = next(
            r
            for r in d
            if r["batch"] == "original"
            and r["tolerance"] == "combined"
            and r["game"] == "inventory"
        )
        self.assertEqual(
            [int(row[k]) for k in ["slots", "both", "pairs"]], [30, 537, 621]
        )

    def test_browser(self):
        rows = table("browser")
        self.assertEqual(len(rows), 8)
        for r in rows:
            self.assertEqual(r["n"], "12")
            if r["actor"] != "A16":
                self.assertEqual(
                    [r[k] for k in ["passed", "drag6", "empty"]], ["12", "12", "0"]
                )
        fixture = table("fixture")
        self.assertEqual(sum(int(r["n"]) for r in fixture), 160)
        self.assertEqual(
            sum(
                int(r["ok"])
                for r in fixture
                if r["actor"] == "R49" and r["task"] == "drag"
            ),
            58,
        )

    def test_unseen_scales(self):
        d = table("scales")
        self.assertFalse(
            {r["scale"] for r in d if r["batch"] == "development"}
            & {r["scale"] for r in d if r["batch"] == "new"}
        )
        for a, want in [("R49", [44, 16, 20, 8]), ("R49b", [48, 16, 23, 8])]:
            self.assertEqual(
                [
                    sum(
                        int(r["ok"])
                        for r in d
                        if r["batch"] == b and r["task"] == k and r["actor"] == a
                    )
                    for b in ["development", "new"]
                    for k in ["drag", "click"]
                ],
                want,
            )

    def test_planner(self):
        d = table("planner")
        self.assertEqual([r["usable"] for r in d], ["0", "0", "0", "6"])
        self.assertEqual(len(table("talents")), 4)
        for r in table("talents"):
            self.assertEqual(r["reference"], r["balance"])
            self.assertEqual(r["unknown_price"], r["unknown_prereq"])
            self.assertEqual(r["unknown_price"], "1")
        for r in table("outcomes"):
            self.assertEqual(
                [r[k] for k in ["actual", "stale", "other_target", "missing"]],
                ["confirmed", "unchanged", "wrong_slot", "unverified"],
            )
        self.assertEqual(sum(int(r["n"]) for r in table("joint")), 16)

    def test_unavailable(self):
        d = table("presence")
        refs = [
            r
            for r in d
            if r["batch"] == "original" and r["weight"] in ("original", "1")
        ]
        self.assertEqual([r["moved"] for r in refs], ["23", "9"])
        self.assertEqual([r["correct"] for r in refs], ["94", "81"])


if __name__ == "__main__":
    unittest.main()
