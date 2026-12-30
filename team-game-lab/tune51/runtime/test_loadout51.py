"""Contract tests. No game input or external inference."""

import unittest
from unittest.mock import patch, MagicMock
from pathlib import Path
import tempfile
import json
import trial50
from adjust51 import gesture
from build51 import critique, proposal
from checkitem51 import receipt
from cooperate49 import verify
from identity51 import agrees
from inspect51 import normalize, same_item
from types import SimpleNamespace


class TestLoadout(unittest.TestCase):
    def setUp(self):
        self.obs = dict(
            main=["Rare-甲", "Unusual-甲", "普通品"],
            panel="inventory",
            bagCards=[
                dict(rarity="Rare", name="乙", box=[11, 8, 7, 9]),
                dict(rarity="Unusual", name="乙", box=[31, 15, 7, 11]),
            ],
        )
        self.slots = ["主栏第1格", "主栏第2格", "主栏第3格"]
        self.p = dict(
            zip(self.slots, ["Rare-甲", "Rare-乙", "普通品"]), first=self.slots[1]
        )

    def test_decision(self):
        self.assertFalse(critique(self.obs, self.p))
        (goal,) = proposal(self.obs, self.p)
        self.assertEqual(
            verify(
                goal, self.obs, dict(self.obs, main=["Rare-甲", "Rare-乙", "普通品"])
            ),
            "confirmed",
        )
        self.assertEqual(
            verify(
                goal, self.obs, dict(self.obs, main=["Rare-乙", "Unusual-甲", "普通品"])
            ),
            "wrong_slot",
        )
        self.assertEqual(verify(goal, self.obs, self.obs), "unchanged")

    def test_missing(self):
        self.assertFalse(proposal(dict(self.obs, bagCards=[]), self.p))

    def test_duplicate(self):
        self.p[self.slots[2]] = "Rare-乙"
        self.assertTrue(critique(self.obs, self.p))
        self.assertFalse(proposal(self.obs, self.p))

    def test_rank_inversion(self):
        self.p.update(
            dict(zip(self.slots, ["Rare-乙", "Unusual-甲", "普通品"])),
            first=self.slots[0],
        )
        self.assertTrue(critique(self.obs, self.p))

    def test_no_first(self):
        self.p.update(first="保留")
        self.assertFalse(proposal(self.obs, self.p))

    def test_item(self):
        self.assertEqual(normalize(" 乙 ×2 "), "乙")
        self.assertTrue(
            agrees("Rare-乙", dict(name="乙 x2", tier="稀有", color="蓝紫色"))
        )
        self.assertFalse(agrees("Rare-乙", dict(name="乙", tier="罕见", color="黄色")))

    def test_observed_tier(self):
        self.assertTrue(same_item("Unusual-甲", dict(tier="罕见", name="甲 ×2")))
        self.assertFalse(same_item("Rare-甲", dict(tier="罕见", name="甲 ×2")))
        self.assertFalse(same_item("Unusual-乙", dict(tier="罕见", name="甲 ×2")))

    def test_pointer(self):
        self.assertTrue(
            receipt("Rare-乙", dict(name="乙 x2"), [11, 9], self.obs, self.obs)
        )
        for name, cursor in [
            ("乙", [32, 16]),
            ("未知", [11, 8]),
            ("甲", [11, 8]),
            ("乙", [19, 9]),
        ]:
            self.assertFalse(
                receipt("Rare-乙", dict(name=name), cursor, self.obs, self.obs)
            )
        self.assertFalse(
            receipt(
                "Rare-乙",
                dict(name="乙"),
                [11, 9],
                self.obs,
                dict(self.obs, panel=None),
            )
        )

    def test_ambiguous(self):
        self.obs["bagCards"] *= 2
        self.assertFalse(
            receipt("Rare-乙", dict(name="乙"), [11, 9], self.obs, self.obs)
        )

    def test_gesture(self):
        self.assertFalse(gesture(dict(dx=0, dy=0, keys=[[]] * 6), False))
        self.assertTrue(gesture(dict(dx=1, dy=0, keys=[["LB"]] * 6), True))
        self.assertFalse(gesture(dict(dx=1, dy=0, keys=[["LB"]] + [[]] * 5), True))

    def test_timeout(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(trial50, "SETTING", Path(d) / "s.json"),
            patch.object(trial50, "_field_turn", side_effect=TimeoutError) as send,
        ):
            env = dict(
                until=1,
                phase="review",
                dir=d,
                weights=d,
                code=d,
                continuous=True,
                resume=True,
            )
            trial50.SETTING.write_text(json.dumps(env))
            live = SimpleNamespace(cancel=MagicMock())
            self.assertTrue(trial50.field_turn(live, {}, {}, None, None))
            self.assertEqual(send.call_count, 1)
            self.assertEqual(trial50.settings()["phase"], "engage")
            live.cancel.wait.assert_called_once_with(2)
            trial50.SETTING.write_text(json.dumps(dict(env, continuous=False)))
            self.assertFalse(trial50.settings())


if __name__ == "__main__":
    unittest.main()
