"""只用本地构造数据的评分和隔离回归。"""

from collections import Counter
import unittest
import actions
import real
import run
import suite


def trial(scene, expected, events, **overrides):
    data = {
        "scenario": {"scene": scene, "expected": expected},
        "status": "valid",
        "cmd": {"dx": 0, "dy": 0, "keys": [expected]},
        "receipt": {
            "events": [dict(name=name, key=key, t=t) for name, key, t in events]
        },
    }
    data.update(overrides)
    return data


class ScopeTests(unittest.TestCase):
    def test_native_groups_complete(self):
        cases = list(run.native_cases(4))
        self.assertEqual(len({r["seed"] for r in cases}), 96)
        self.assertEqual(
            Counter(r["scene"] for r in cases),
            Counter({s: 4 for s in suite.REQUIRED["native"]}),
        )
        self.assertFalse(any(ch.isdigit() for r in cases for ch in r["goal"]))

    def test_paired_prompts_and_balanced_absence(self):
        cases = list(run.menu_cases())
        self.assertEqual(len({r["seed"] for r in cases}), 36)
        self.assertEqual(Counter(r["goal"] for r in cases).most_common()[-1][1], 2)
        for word in suite.panels.WORDS:
            pair = [r for r in cases if r["icon"] == word]
            self.assertEqual([r["expected"] for r in pair], [["LB"], []])
            self.assertEqual(pair[0]["goal"], pair[1]["goal"])

    def test_transport_includes_canonical_keys(self):
        cases = list(run.transport_cases())
        self.assertEqual({r["scene"] for r in cases}, suite.REQUIRED["transport"])
        self.assertEqual(
            {r["cmd"]["keys"][0][0] for r in cases if r["scene"] == "single"},
            suite.FROZEN_KEYS,
        )
        self.assertTrue(all(r["outcome"] == "pass" for r in actions.rejected()))

    def test_click_send_without_hit_fails(self):
        row = trial("menu", ["LB"], [("mousedown", "LB", 0), ("mouseup", "LB", 120)])
        row["receipt"]["inside"] = False
        self.assertEqual(actions.score(row, "menus"), "click_miss")

    def test_empty_action_and_invalid_distinct(self):
        for scene, keys, reason in [
            ("idle", [], "ok"),
            ("mine", ["LB"], "idle"),
            ("aim", [], "idle"),
        ]:
            self.assertEqual(actions.score(trial(scene, keys, []), "native"), reason)
        self.assertEqual(
            actions.score(trial("missing", [], [], cmd=None), "native"), "invalid"
        )

    def test_sequence_is_not_a_chord(self):
        row = trial(
            "jump",
            ["w", "Space"],
            [
                ("keydown", "w", 0),
                ("keyup", "w", 33),
                ("keydown", "Space", 40),
                ("keyup", "Space", 80),
            ],
        )
        self.assertEqual(actions.score(row, "native"), "not_simultaneous")

    def test_hold_and_release(self):
        row = trial("move", ["w"], [("keydown", "w", 2)])
        self.assertEqual(actions.score(row, "native"), "unbalanced")
        row["receipt"]["events"].append(dict(name="keyup", key="w", t=42))
        self.assertEqual(actions.score(row, "native"), "short_hold")
        row["receipt"]["events"][-1]["t"] = 152
        self.assertEqual(actions.score(row, "native"), "ok")

    def test_two_buttons_released_separately(self):
        row = trial(
            "mouse_combo",
            ["LB", "RB"],
            [
                ("mousedown", "LB", 0),
                ("mousedown", "RB", 1),
                ("mouseup", "LB", 35),
                ("mouseup", "RB", 70),
            ],
        )
        row["cmd"]["keys"] = [["LB", "RB"], ["RB"], []]
        row["scenario"]["cmd"] = row["cmd"]
        self.assertEqual(actions.score(row, "transport"), "ok")

    def test_reference_drag_requires_continuous_hold(self):
        ref = dict(dx=24, dy=35, keys=[["LB"]] * 5)
        self.assertEqual(real.compare(ref, ref), "match")
        self.assertEqual(
            real.compare(dict(ref, keys=[["LB"], [], ["LB"]]), ref), "hold"
        )

    def test_prompts_never_include_receipts_or_labels(self):
        data = {
            "domain": "native",
            "frame": "image.png",
            "id": "sample",
            "detail": {
                "case": {"goal": "等待", "expected": ["LB"]},
                "packet": {"dx": 37},
            },
        }
        self.assertEqual(
            suite.prompt(data), dict(id="sample", image="image.png", goal="等待")
        )
        self.assertIsNone(suite.prompt(dict(data, domain="minecraft")))

    def test_partial_or_duplicate_data_fails_closed(self):
        with self.assertRaises(ValueError):
            suite.validate([])
        r = next(actions.rejected())
        with self.assertRaisesRegex(ValueError, "duplicate"):
            suite.validate([r, r])

    def test_sensitive_paths_not_allowed(self):
        for path in ("/tmp/a.png", "live/../x", "records/../../x"):
            with self.assertRaises(ValueError):
                suite.checked_path(path)
