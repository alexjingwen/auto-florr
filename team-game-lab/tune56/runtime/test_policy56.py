import unittest
from unittest.mock import patch
import numpy as np
import policy56 as p, team_mc as mc
import retrieve56 as retr


class Policy(unittest.TestCase):
    def test_bijection(self):
        choices = [
            "放置 x（背包已有3）",
            "放置 x",
            "采集 wood 12格需接近",
            "采集 wood 12格需接近（另一列）",
        ]
        self.assertSetEqual(
            set(p.display(choices, "委托").values()),
            set(choices + ["委托", "自由操作", "等待观察"]),
        )

    def test_select_text(self):
        def tok(x):
            return list(x.encode())

        with (
            patch.object(p, "tokens", side_effect=tok),
            patch.object(p, "context", return_value=()),
            patch.object(p, "hidden", return_value=np.array([1.0, 0.0])),
        ):
            v = np.zeros((256, 2))
            v[97, 0] = 0.4
            A = np.array([[1.0, 0.0]])
            B = np.zeros((256, 1))
            B[98] = 1
            menu = ["ad", "ac", "bb", "ba"]
            self.assertEqual(p.Decision("x", {}, menu, v).draw()[0], "ac")
            d = p.Decision("x", {}, menu, v, (A, B, 1.0))
            label, steps = d.draw()
            self.assertEqual(label, "bb")
            self.assertEqual(len(steps), 2)
            self.assertTrue(
                all(d.draw(np.random.default_rng(i))[0] in menu for i in range(10))
            )

    def test_no_invented_action(self):
        with self.assertRaises(ValueError):
            p.role("other", {}, {}, "a", "p")
        with patch.object(p, "briefing", return_value=dict(goal="寻找空地", views=4)):
            self.assertEqual(p.role("a", {}, {}, "a", "p")["views"], 4)

    def test_aggregate(self):
        s = dict(
            options=[dict(kind="smeltInput", name="raw_iron", out="iron_ingot", at={})],
            inventory=[["raw_iron", 1]],
        )
        row = next(iter(mc.planning_offers(s).values()))
        self.assertTrue(mc.native_option(dict(task="play", route=row)))

    def test_kb(self):
        s = dict(inventory=[["a", 1]])
        with patch.object(retr, "locale", return_value={"item.minecraft.a": "物品"}):
            self.assertEqual(retr.names(s), "物品")

    def test_conflict(self):
        with patch.object(
            retr.game_knowledge,
            "context",
            side_effect=[
                dict(nodes=[{"id": "1"}], digest="a"),
                dict(nodes=[{"id": "2"}], digest="b"),
            ],
        ):
            self.assertEqual(retr.library({}, [], "goal")["nodes"], [dict(id="1")])


if __name__ == "__main__":
    unittest.main()


class CraftReceipts(unittest.TestCase):
    def test_final_state_wins(self):
        before = dict(kind="craft", name="item", ok=True)
        for delta in [None, {}, {"ingredient": -1}, {"item": 0}]:
            self.assertFalse(mc.craft_receipt(before, delta)["ok"])
        self.assertIs(mc.craft_receipt(before, {"item": 1}), before)
        self.assertTrue(before["ok"])
        other = dict(kind="equip", ok=True)
        self.assertIs(mc.craft_receipt(other, {}), other)
        fail = dict(before, ok=False)
        self.assertIs(mc.craft_receipt(fail, {"item": 1}), fail)


class Experience(unittest.TestCase):
    def test_numeric_history_is_observation_only(self):
        evidence = {"ore": {"partial": [0, 7, None]}}
        pressure = {"elapsed": 38}
        obs = p.describe(
            dict(resourceEvidence56=evidence,pressure56=pressure),
            "go", [], {}, [], {}, [],
        )
        self.assertIn(evidence, obs.values())
        self.assertIn(pressure, obs.values())
        self.assertEqual(p.menu({"a": 0}, "b"), ["a", "b", "自由操作", "等待观察"])
