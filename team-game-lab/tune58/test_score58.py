import unittest
from score58 import loops, stalls, received, far, stats, placed, made, milestone, pct


def row(i=1, **updates):
    s = dict(life=0, held=None, gear={}, station=None, stock={})
    r = dict(
        i=i,
        meta=dict(completion=11, ms=200, think=True),
        t=i,
        at=i + 0.1,
        end=i + 0.8,
        until=20 * i,
        ok=False,
        status="executed",
        name="oak_log",
        kind="gather",
        uid="same",
        distance=10,
        detail="target not in reach",
        dead=0,
        delta={},
        move=0.2,
        before=s,
        current=s,
        after=s,
        menu=[],
        gather=[],
        inputs=1,
        valid=True,
    )
    r.update(updates)
    return r


def log(i, **updates):
    r = row(i, ok=True, detail="wood collected", delta={"oak_log": 1})
    r.update(updates)
    return r


class Checks(unittest.TestCase):
    def test_both_evidence_and_life(self):
        self.assertTrue(received(log(1)))
        for bad in (
            dict(detail="wood pickup unconfirmed"),
            dict(delta={"birch_log": 1}),
            dict(delta={}),
            dict(status="stale"),
            dict(dead=1),
            dict(inputs=0),
        ):
            self.assertFalse(received(log(1, **bad)))

    def test_distance(self):
        self.assertTrue(far(log(1)))
        self.assertFalse(far(log(1, distance=9.9)))
        x = stats([row(1), log(2, distance=2)])
        self.assertEqual(
            (x["wood"], x["far"], x["far_confirmed"], x["far_later"]), (1, 1, 0, 1)
        )

    def test_changed_block(self):
        self.assertEqual(loops([row(i, detail="block changed") for i in range(5)]), [])

    def test_escape(self):
        r = [row(i) for i in range(1, 7)]
        self.assertEqual(loops(r)[0]["outcome"], "truncated")
        self.assertEqual(loops(r + [row(7, kind="wait"), log(8)])[0]["outcome"], "gain")
        self.assertEqual(loops(r + [row(7), row(8), log(9)])[0]["outcome"], "no_gain")
        self.assertEqual(len(loops(r)), 1)
        self.assertFalse(loops([row(i, kind="wait") for i in range(6)]))
        self.assertEqual(stalls(r)[0]["n"], 6)

    def test_gear(self):
        a = row(1, kind="craft", name="stone_pickaxe", ok=True, delta={"stick": -2})
        b = row(2, kind="place", name="crafting_table", ok=True)
        self.assertFalse(made(a))
        self.assertFalse(placed(b))
        a["delta"]["stone_pickaxe"] = 1
        b["delta"]["crafting_table"] = -1
        self.assertEqual(
            [x["event"] for x in milestone([a, b])],
            ["craft:stone_pickaxe", "place:crafting_table"],
        )

    def test_timings(self):
        self.assertEqual(pct(range(1, 21)), [10.5, 19])


if __name__ == "__main__":
    unittest.main()
