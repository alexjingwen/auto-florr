"""用受控张量测试奖励方向及隔离，不启动游戏或载入权重。"""

import unittest
from collections import Counter
import sweep35 as s
from limit35 import edge
from fresh35 import cases
from rank35 import outcome, stats, rank_key, active
from audit35 import paired
from judge import decode
from reward import IDLE

mx = s.mx


class CostTest(unittest.TestCase):
    def gradient(self, prices, wait=False, point=True):
        # 两列动作、分隔符、结束符、未变词表。错误动作的分数刻意较高。
        weights = {"A": mx.ones((1, 1)), "B": mx.zeros((1, 2))}
        x = (
            mx.ones((1, 1)),
            mx.array([[0.0, 2.0, 1.0, -5.0, -4.0]]),
            mx.array([2 if wait else 0]),
            mx.zeros((1,)),
            mx.array([-1 if wait else 2]),
            mx.array([float(point)]),
            mx.ones((1, 2)),
            mx.array(prices),
        )
        value, g = mx.value_and_grad(s.loss)(weights, *x)
        return value.item(), g["B"].tolist()[0]

    def test_idle_only(self):
        _, ref = self.gradient([0.0, 0.0, 0.0])
        _, new = self.gradient([1.0, 0.0, 0.0])
        self.assertLess(new[0], ref[0])
        self.assertAlmostEqual(new[1], ref[1], places=6)

    def test_other_rival(self):
        _, ref = self.gradient([0.0, 0.0, 0.0])
        _, new = self.gradient([0.0, 1.0, 0.0])
        self.assertLess(new[0], ref[0])
        self.assertGreater(new[1], ref[1])

    def test_ignore_unrelated_penalties(self):
        self.assertEqual(
            self.gradient([0.0, 0.0, 0.0]), self.gradient([0.0, 0.0, 30.0])
        )
        self.assertEqual(
            self.gradient([0.0, 0.0, 1.0], True), self.gradient([1.0, 2.0, 1.0], True)
        )
        self.assertEqual(
            self.gradient([0.0, 0.0, 0.0], False, False),
            self.gradient([1.0, 1.0, 30.0], False, False),
        )

    def test_wait_price(self):
        _, ref = self.gradient([0.0, 0.0, 0.0], True)
        _, new = self.gradient([0.0, 0.0, 1.0], True)
        self.assertGreater(new[1], ref[1])

    def test_grid(self):
        jobs = list(s.plans()) + list(s.refine()) + list(edge())
        self.assertEqual(len(set(n for n, v in jobs)), 53)
        self.assertEqual(len(set(v for n, v in jobs)), 53)
        self.assertAlmostEqual(s.MASS["menu"] + s.MASS["panel"], 0.6)


class ScoringTest(unittest.TestCase):
    def test_disjoint(self):
        dev, test = cases("dev"), cases("test")
        self.assertEqual((len(dev), len(test)), (40, 132))
        for k in ("seed", "goal"):
            self.assertFalse(set(x[k] for x in dev) & set(x[k] for x in test))
        self.assertEqual(sum(map(active, test)), 100)
        self.assertEqual(sum(r["scene"] == "menu_absent" for r in test), 18)

    def test_score(self):
        self.assertEqual(outcome(True, "idle"), "idle")
        self.assertEqual(outcome(False, "ok"), "wait")
        self.assertEqual(outcome(False, "invalid"), "false")
        self.assertEqual(outcome(True, "invalid"), "invalid")
        self.assertEqual(
            stats(Counter(hit=1, idle=1, wrong=1, invalid=1, wait=1, false=1))[
                "utility"
            ],
            -1.25,
        )
        self.assertTrue(decode(IDLE))
        self.assertIsNone(decode(""))

    def test_ties(self):
        prefer = dict(tag="b", **stats(Counter(hit=1)))
        other = dict(tag="a", **stats(Counter(wait=1)))
        self.assertLess(rank_key(prefer), rank_key(other))

    def test_pairs(self):
        rows = [
            dict(tag="a", outcome="hit", id=1, cluster="click"),
            dict(tag="b", outcome="idle", id=1, cluster="click"),
        ]
        result = paired(rows, "a", "b")
        self.assertEqual(result["interval"], [1.25, 1.25])
        with self.assertRaises(ValueError):
            paired(rows, "a", "c")


if __name__ == "__main__":
    unittest.main()
