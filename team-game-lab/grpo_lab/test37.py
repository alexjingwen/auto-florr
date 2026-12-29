"""不载入主干权重，检查评分、组内标准化、概率比和恢复上限。"""

import unittest
import numpy as np
import env37  # noqa: F401
from samples34 import packet
from judge import decode
from recovery37 import recover
from native37 import loss, grade, gather, standardized, mx, nn
from audit37 import paired
from check_transfer37 import alternatives, click_kind


class CheckPolicy(unittest.TestCase):
    def setUp(self):
        self.rest = packet()
        self.a = packet("A")
        self.b = packet("D")

    def test_credit(self):
        self.assertEqual(grade(decode(self.rest), self.a)[1], "unwanted")
        self.assertEqual(grade(decode(self.rest), self.rest)[1], "wait")
        self.assertEqual(grade(decode(self.a), self.rest)[1], "idle")
        self.assertGreater(
            grade(decode(self.a), self.a)[0], grade(decode(self.a), self.rest)[0]
        )
        self.assertLess(
            grade(decode(self.a), self.b)[0], grade(decode(self.a), self.rest)[0]
        )
        self.assertEqual(grade(decode(self.a), "")[1], "invalid")

    def test_spatial(self):
        ref = decode(packet("LB", 100, 20))
        self.assertEqual(grade(ref, packet("LB", 1, 5))[1], "wrong")
        self.assertEqual(grade(ref, packet("", 40, 10))[1], "progress")
        self.assertEqual(grade(ref, packet("LB", 94, 17))[1], "near")

    def test_standardization(self):
        self.assertTrue(np.all(standardized([-1.0] * 8) == 0.0))
        x = standardized([1, -1, 0, 1])
        self.assertAlmostEqual(float(np.mean(x)), 0, 5)
        self.assertAlmostEqual(float(np.std(x)), 1, 5)

    def test_ratio_gradient_and_padding(self):
        x = mx.array([[[1.0, 0.0], [3.0, 1.0]], [[1.0, 0.0], [2.0, 8.0]]])
        base = mx.array([[[0.4, 0.2], [0.0, 0.0]], [[0.4, 0.2], [0.0, 0.0]]])
        idx = mx.array([[0, 1], [1, 1]])
        params = dict(A=mx.eye(2), B=mx.zeros((2, 2)))
        adv = mx.array([1.0, -1.0])
        mask = mx.array([[1.0, 0.0], [1.0, 0.0]])
        for t in (0.7, 1.0, 1.35):
            old = gather(nn.log_softmax(base / t, axis=-1), idx)
            args = x, base, idx, old, mask, adv, t, 0.06
            value, g = mx.value_and_grad(loss)(params, *args)
            self.assertAlmostEqual(float(value.item()), 0, 6)
            self.assertAlmostEqual(g["B"][0, 0].item(), -0.5 / t, 5)
            self.assertEqual(g["B"][1, 1].item(), 0.0)
            d = mx.array([[0.001, 0.0], [0.0, 0.0]])
            f = lambda sign: loss(dict(params, B=d * sign), *args).item()
            self.assertAlmostEqual((f(1) - f(-1)) / 0.002, g["B"][0, 0].item(), 3)
            self.assertGreater(f(-2000), f(2000))

    def test_recovery(self):
        kw = dict(
            same_task=True, unchanged=True, sent=False, waiting=False, urgent=False
        )

        def run(options, **overrides):
            return recover(self.rest, self.rest, options, **dict(kw, **overrides))

        for key in kw:
            self.assertEqual(run([self.a], **{key: not kw[key]}), self.rest)
        self.assertEqual(run([self.rest, "", self.a]), self.a)
        self.assertEqual(run([self.a, self.b], agree=True), self.rest)
        self.assertEqual(run([self.a, self.b, self.b], agree=True), self.b)
        self.assertEqual(run([self.rest] * 4 + [self.b]), self.rest)
        self.assertEqual(recover("", self.rest, [self.a], **kw), self.rest)
        self.assertEqual(recover(self.rest, self.b, [self.a], **kw), self.b)

    def test_transfer_quorum(self):
        # 每个温度三个独立抽样，候选只合并相同序号的抽样。
        candidates = [self.rest] + [self.a, self.rest, self.b] * 4 + [self.b] * 3
        self.assertEqual(alternatives(candidates, 0, 3, None)["vote"], self.a)
        self.assertEqual(alternatives(candidates, 1, 3, None)["vote"], self.rest)
        self.assertEqual(alternatives(candidates, 2, 3, None)["vote"], self.b)
        self.assertEqual(
            alternatives(candidates, 0, 3, self.rest)["menu_vote"], self.rest
        )
        self.assertEqual(alternatives(candidates, 0, 3, self.b)["menu_vote"], self.b)
        candidates[0] = self.a
        self.assertEqual(alternatives(candidates, 2, 3, self.b)["menu_vote"], self.a)

    def test_click_kind(self):
        self.assertEqual(click_kind(self.rest), "idle")
        self.assertEqual(click_kind(packet("", 17, 35)), "move_only")
        self.assertEqual(click_kind(packet("LB", 17, 35)), "left_button")
        self.assertEqual(click_kind(self.a), "other_input")
        self.assertEqual(click_kind("malformed"), "invalid")

    def test_paired(self):
        v = paired(
            "a", "b", {"a": ["hit", "idle", "idle"], "b": ["wrong", "hit", "wrong"]}
        )
        self.assertEqual(
            (v["lost"], v["gained"], v["idle_to_hit"], v["idle_to_wrong"]), (1, 1, 1, 1)
        )


if __name__ == "__main__":
    unittest.main()
