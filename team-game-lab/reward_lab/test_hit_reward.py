import unittest
from reward import reward, IDLE, outcome
from hit_reward import click_reward, distance, region_loss


def click(x, y):
    return IDLE.replace("0 0 0", f"{x} {y} 0").replace(
        "<|action_sep|>", "<|action_sep|> LB", 1
    )


class HitRewardTests(unittest.TestCase):
    box = (30, 40, 69, 59)
    sample = dict(origin=(20, 30), box=box, others=[(72, 40, 88, 60)])

    def test_full_reward_everywhere_inside(self):
        for x in range(30, 70):
            for y in range(40, 60):
                self.assertEqual(click_reward((x, y), self.box), 1)
        for x, y in [(10, 10), (49, 29), (30, 20)]:
            self.assertEqual(reward(click(28, 18), click(x, y), region=self.sample), 1)

    def test_monotonic_and_diagonal(self):
        self.assertEqual(distance((72, 63), self.box), 5)
        scores = [click_reward((69 + i, 47), self.box) for i in [0, 1, 2, 20, 400]]
        self.assertTrue(all(a > b for a, b in zip(scores, scores[1:])))
        self.assertLess(scores[1], 0)
        self.assertGreater(scores[1], -1)
        self.assertLess(scores[-1], -1)

    def test_scale_and_translation(self):
        self.assertEqual(
            click_reward((70, 54), self.box), click_reward((81, 17), (0, 0, 79, 39))
        )
        self.assertEqual(distance((5, 5), (5, 5, 5, 5)), 0)
        with self.assertRaises(ValueError):
            distance((1, 2), (4, 5, 2, 0))

    def test_wrong_button_not_a_near_miss(self):
        self.assertEqual(reward(click(28, 18), click(52, 12), region=self.sample), -1.5)
        self.assertEqual(click_reward(None, None), 1)
        self.assertEqual(click_reward(None, self.box), -1)
        self.assertEqual(click_reward((33, 51), None), -1.5)

    def test_omissions_and_bad_actions(self):
        ref = click(25, 15)
        for a in [
            ref.replace("LB", "RB"),
            ref.replace("LB", "LB W"),
            ref.replace("LB", ""),
            ref.replace("LB", "LB<|action_sep|> LB").replace(
                "<|action_sep|><|action_end|>", "<|action_end|>"
            ),
        ]:
            self.assertEqual(reward(ref, a, region=self.sample), -1.5)
        self.assertEqual(reward(ref, IDLE, region=self.sample), -1)
        self.assertEqual(reward(ref, "", region=self.sample), -2)
        self.assertEqual(reward(ref, click(10, 10)), -1.5)

    def test_miss_is_not_an_idle(self):
        self.assertEqual(outcome(-1.0, IDLE), "idle")
        self.assertEqual(outcome(-1.0, click(0, 0)), "other")

    def test_training_matches_scoring_without_center_gradient(self):
        import mlx.core as mx
        import numpy as np

        samples = [(30, 40), (50, 50), (69, 59), (70, 50), (27, 36)]
        x = mx.array(samples, dtype=mx.float32)
        b = mx.array([self.box] * len(samples), dtype=mx.float32)
        np.testing.assert_allclose(
            np.asarray(1 - region_loss(x, b)),
            [click_reward(p, self.box) for p in samples],
            atol=2e-7,
        )
        grad = mx.grad(lambda t: region_loss(t, b).sum())(x)
        g = np.asarray(grad)
        np.testing.assert_array_equal(g[:3], 0)
        self.assertTrue(np.isfinite(g).all())
        self.assertGreater(g[3, 0], 0)
        self.assertTrue((g[4] < 0).all())
