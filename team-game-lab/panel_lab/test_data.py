"""Small regression fixtures for the four-batch split and weak labels."""

import unittest
from unittest.mock import patch

import numpy as np
import fit
import samples
from labels import BUTTONS


class DataTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(42)
        self.tiles = rng.integers(
            0, 256, (len(fit.WORDS) + 3, 20, 40, 2), dtype=np.uint8
        )
        self.train = [
            self.example(str(i), self.tiles[i], label)
            for i, label in enumerate(fit.WORDS)
        ]
        self.valid = [self.example("v", self.tiles[-1], "确定")]

    def example(self, key, tile, goal, positive=True):
        return (
            key,
            goal,
            {goal: (24, 18)} if positive else {},
            tile[None],
            np.array([[24.0, 18.0, 12.0]]),
            key,
        )

    def build(self):
        with (
            patch.object(
                fit,
                "sources",
                side_effect=lambda train, n: self.train if train else self.valid,
            ),
            patch.object(fit, "guard"),
            patch("builtins.print"),
        ):
            return fit.prepare(4)[0]

    def test_seed_groups_and_test_layouts(self):
        self.assertEqual(fit.WORDS[:-1], BUTTONS)
        self.assertFalse(
            (fit.OLD_TRAIN | fit.NEW_TRAIN) & (fit.OLD_VALID | fit.NEW_VALID)
        )
        for tag, group in samples.SPLITS.items():
            train = tag.startswith("batch")
            for game, _, seed in group:
                self.assertIn(seed, fit.NEW_TRAIN if train else fit.NEW_VALID)
                self.assertIn(
                    game, {"forge", "fleet", "raid"} if train else {"cabinet"}
                )

    def test_validation_family_blocked_despite_different_contrast(self):
        other = self.tiles[-1].copy()
        other[:, :, 1] ^= 12
        self.assertNotEqual(fit.fingerprint(other), fit.fingerprint(self.tiles[-1]))
        self.train.append(self.example("new", other, "确认"))
        self.assertEqual(len(self.build()[0]), len(fit.WORDS))

    def test_unknown_labels_stay_unknown_after_merge(self):
        for i, word in enumerate(("确定", "确认", "确认")):
            self.train.append(self.example("m" + str(i), self.tiles[-2], word, False))
        x, y, m, _ = self.build()
        self.assertEqual(len(x), len(fit.WORDS) + 1)
        self.assertEqual(np.array(y)[-1].sum(), 0)
        np.testing.assert_array_equal(
            np.array(m)[-1], [1, 1] + [0] * (len(fit.WORDS) - 2)
        )

    def test_inconsistent_tiles_stay_blocked(self):
        for i, word in enumerate(("确定", "确认", "确认")):
            self.train.append(self.example("c" + str(i), self.tiles[-2], word))
        self.assertEqual(len(self.build()[0]), len(fit.WORDS))

    def test_duplicate_frame_aborts_training(self):
        self.train.extend(self.valid)
        with self.assertRaisesRegex(ValueError, "duplicate frame"):
            self.build()
