"""Numerical tests for the actual clipped token optimizer and delayed rewards."""

import unittest
import numpy as np
from train56 import sampled_gradient, softmax, prepare
from reward56 import score


def sample(**kwargs):
    obs = dict(hp=18, gear={}, stock=1, tier=2)
    return dict(
        dict(
            start=obs,
            end=obs,
            deaths=0,
            gain=0,
            kind="gather",
            ok=False,
            confirmed=False,
            clear=False,
            stagnant=False,
        ),
        **kwargs,
    )


class GRPO(unittest.TestCase):
    def test_difference(self):
        z = np.array([0.21, 0.06, -0.27])
        ref = softmax(np.array([0.33, -0.22, 0.19]))
        adv = np.array([0.3, -1.7, -0.6, 1.3])
        ix = np.array([0, 2, 1, 1])
        w = np.array([0.01, 0.04, 0.05, 0.01])
        for old in (np.array([0.1, 0.3, 0.6]), softmax(z)):

            def f(x):
                p = softmax(x)
                ratio = p[ix] / old[ix]
                clipped = np.minimum(ratio * adv, np.clip(ratio, 0.8, 1.2) * adv)
                return w @ clipped - 0.04 * w.sum() * (p @ np.log(p / ref))

            h = 1e-5
            est = np.array([(f(z + a * h) - f(z - a * h)) / (2 * h) for a in np.eye(3)])
            np.testing.assert_allclose(
                est, sampled_gradient(softmax(z), old, ref, adv, ix, w), atol=2e-8
            )

    def test_tied(self):
        p = np.array([0.7, 0.3])
        w = np.array([0.25, 0.25])
        np.testing.assert_array_equal(
            sampled_gradient(p, p, p, np.zeros(2), np.arange(2), w), np.zeros(2)
        )

    def test_offpolicy(self):
        e = dict(
            id="other",
            nodes=[(np.ones(2), np.array([0, 1]), np.array([0.01, 0.99]))],
            live=True,
            temp=2.0,
        )
        with self.assertRaisesRegex(ValueError, "off-policy"):
            prepare(e, np.eye(2), None, 1, None)

    def test_wait(self):
        self.assertGreater(
            score(sample(kind="wait", stagnant=True)), score(sample(stagnant=True))
        )
        self.assertEqual(score(sample(ok=True)), 0)

    def test_death(self):
        self.assertLess(score(sample(gain=4, confirmed=True, clear=True, deaths=1)), 0)
        self.assertLess(
            score(
                dict(
                    parts=[
                        sample(gain=1, confirmed=True),
                        sample(gain=1, deaths=1, confirmed=True),
                    ],
                    deaths=1,
                )
            ),
            0,
        )

    def test_material(self):
        self.assertGreater(
            score(sample(gain=-1, ok=True, kind="craft")), score(sample(gain=-1))
        )
        self.assertGreater(score(sample(gain=1, confirmed=True)), score(sample(gain=1)))

    def test_no_respawn_shaping(self):
        r = sample(deaths=1)
        r["end"] = dict(r["end"], hp=20)
        self.assertEqual(score(r), -1)


if __name__ == "__main__":
    unittest.main()
