"""These synthetic post-processing fixtures never run in a game."""

import unittest
from test_score58 import row
from stages59 import verified, one, stats, craft_evidence


def craft(**changes):
    r = row(
        kind="craft",
        name="stone_pickaxe",
        quantity=1,
        ok=True,
        detail="crafted",
        recipe=["stick×1", "stick×1", "cobblestone×3"],
        delta={"stick": -2, "cobblestone": -3, "stone_pickaxe": 1},
        requires_table=True,
        mining=[],
    )
    r["current"] = dict(r["current"], stock={"stick": 3, "cobblestone": 4})
    r["after"] = dict(
        r["after"], stock={"stick": 1, "cobblestone": 1, "stone_pickaxe": 1}
    )
    r.update(changes)
    return r


class Equipment(unittest.TestCase):
    def test_consumption(self):
        self.assertTrue(verified(craft()))
        for update in (
            dict(inputs=0),
            dict(quantity=2),
            dict(status="stale"),
            dict(ok=False),
            dict(detail="failed"),
            dict(dead=1),
            dict(valid=False),
            dict(recipe=[]),
            dict(recipe=["stick×3"]),
            dict(delta={"stone_pickaxe": 1}),
        ):
            self.assertFalse(verified(craft(**update)))

    def test_no_phantom(self):
        r = craft()
        r["after"]["stock"].pop("stone_pickaxe")
        self.assertFalse(verified(r))
        self.assertIsNone(stats([r])["first_stone_pick"])

    def test_no_respawn(self):
        r = craft()
        r["after"]["life"] += 1
        self.assertFalse(verified(r))

    def test_no_credit_for_prior_inventory(self):
        r = craft(kind="equip")
        r["after"].update(held="stone_pickaxe", gear={"head": "iron_helmet"})
        info = stats([r])
        self.assertEqual(info["iron_worn"], 1)
        self.assertEqual(info["iron_crafted"], [])
        self.assertIsNone(info["first_stone_pick"])
        self.assertEqual(info["first_stone_held"], [1, 1.0])

    def test_more(self):
        r = craft()
        r["current"]["stock"]["stone_pickaxe"] = 1
        r["after"]["stock"]["stone_pickaxe"] = 2
        self.assertEqual(one(r)["already"], 1)
        self.assertEqual(craft_evidence([r])[0]["cost"]["stick"], 2)

    def test_iron(self):
        r = craft(kind="takeOutput", name="iron_ingot", delta={"iron_ingot": 3})
        info = stats([r])
        self.assertEqual(info["ingot_gains"], 3)
        self.assertEqual(info["iron_crafted"], [])
        self.assertEqual(info["smelt_actions"], 1)
        self.assertEqual(info["iron_worn"], 0)

    def test_terrain_is_not_an_item(self):
        r = craft(kind="gather", name="stone", delta={}, detail="block changed")
        self.assertEqual(stats([r])["cobble_gathered"], 0)
        r["delta"] = {"cobblestone": 1}
        self.assertEqual(stats([r])["cobble_gathered"], 1)
        r["dead"] = 1
        self.assertEqual(stats([r])["cobble_gathered"], 0)

    def test_queue(self):
        r = craft()
        r["meta"].update(queued_ms=150, service_ms=50)
        info = stats([r])
        self.assertEqual(info["host_wait_s"], 0.15)
        self.assertEqual(info["gross_verified"], [0.2, 0.2])
        self.assertEqual(info["backend_verified"], [0.05, 0.05])


if __name__ == "__main__":
    unittest.main()
