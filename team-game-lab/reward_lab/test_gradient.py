"""只用一行模拟投影核对偏好项的梯度方向，不加载模型。"""

import unittest
from train34 import mx, objective


class GradientTest(unittest.TestCase):
    def gradient(self, wait, coefficient):
        # 第 0 列是可学习的按键，第 1 列是冻结分隔符。
        ab = {"A": mx.ones((1, 1)), "B": mx.zeros((1, 1))}
        inputs = (
            mx.ones((1, 1)),
            mx.array([[0.0, 0.0, -9.0, -10.0]]),
            mx.array([int(wait)]),
            mx.zeros((1,)),
            mx.array([-1 if wait else 1]),
            mx.array([2.5 if wait else 2.0]),
            mx.ones((1, 2)),
            coefficient,
        )
        _, g = mx.value_and_grad(objective)(ab, *inputs)
        return g["B"].item()

    def test_move_when_required(self):
        self.assertLess(self.gradient(False, 0.42), self.gradient(False, 0.0))

    def test_wait_when_required(self):
        self.assertGreater(self.gradient(True, 0.42), self.gradient(True, 0.0))
