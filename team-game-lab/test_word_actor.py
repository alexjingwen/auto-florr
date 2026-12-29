"""Small deterministic tests for word selection, abstention and relative actions."""

import unittest
from unittest.mock import patch
import numpy as np

try:
    import word_actor as reader
except ModuleNotFoundError as e:
    if e.name not in ("mlx", "mlx.core", "mlx.nn"):
        raise
    reader = None


@unittest.skipIf(reader is None, "MLX required")
class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.bgr = np.zeros((120, 190, 3), np.uint8)
        self.s = np.zeros((2, len(reader.WORDS)))
        self.s[0, 0] = 0.9999
        self.s[1, 1] = 1.0
        self.offset = np.array([[0.15, -0.1], [0.0, 0.0]])
        self.regions = [(100, 50, 10), (40, 30, 10)]

    def decoded(self):
        return reader.decode(self.regions, self.s, self.offset, ["确定", "确认"])

    def test_select_whole_word_and_refine(self):
        p = self.decoded()
        self.assertEqual(p["确定"][1:], (101.5, 49))
        self.assertEqual(p["确认"][1:], (40, 30))
        self.regions = [(x + 10, y + 8, h) for x, y, h in self.regions]
        self.assertEqual(self.decoded()["确定"][1:], (111.5, 57))

    def test_duplicate_target_abstains(self):
        self.s[1, 0] = 0.991
        self.assertEqual(self.decoded()["确定"][0], 0.0)

    def test_stronger_rival_abstains(self):
        self.s[0, 3] = 1.0
        self.assertEqual(self.decoded()["确定"][0], 0.0)

    def test_empty_and_unknown(self):
        for label in ("确定", "确定了", "开始游戏", "飞船"):
            self.assertIsNone(reader.action(None, None, self.bgr, self.bgr, label)[0])

    def test_refuse_misaligned_views(self):
        self.assertIsNone(
            reader.action(None, None, self.bgr, self.bgr[:110], "确定")[0]
        )

    @patch("button_actor.locate")
    def test_displacement_from_visible_cursor(self, find):
        find.return_value = (60, 20, 1.0)
        with patch.object(
            reader,
            "locate",
            return_value={"确定": (0.999, 45, 57), "飞船": (0.996, 37, 44)},
        ):
            a, info = reader.action(None, None, self.bgr, self.bgr, "确定", True)
            self.assertEqual(a, dict(act=True, dx=-23, dy=24, drag=[8, 13]))
            self.assertEqual(info["reader"], "glyph31")

    def test_drag_needs_two_confident_matches(self):
        with patch.object(
            reader,
            "locate",
            return_value={"确定": (0.999, 45, 57), "飞船": (0.992, 37, 44)},
        ):
            self.assertIsNone(
                reader.action(None, None, self.bgr, self.bgr, "确定", True)[0]
            )

    def test_network_sees_only_image_channels(self):
        m = reader.Reader()
        p, d = reader.classify(m, np.zeros((4, 20, 40, 2), np.uint8))
        self.assertEqual(p.shape, (4, len(reader.WORDS)))
        self.assertEqual(d.shape, (4, 2))
