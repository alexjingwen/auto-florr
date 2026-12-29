"""Offline glyph31/glyph32 compatibility and abstention tests. No checkpoints."""

from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

try:
    import word_actor as reader
except ModuleNotFoundError as e:
    if e.name not in ("mlx", "mlx.core", "mlx.nn"):
        raise
    reader = None


LEGACY = ("确定", "确认", "取消", "继续", "开始", "返回", "飞船")
PANEL = LEGACY[:-1] + (
    "重试",
    "重连",
    "连接",
    "关闭",
    "退出",
    "暂停",
    "恢复",
    "进入",
    "加入",
    "准备",
    "保存",
    "设置",
    "飞船",
)


def strokes(*extra, dark=False):
    """Two connected-component glyphs and optional neighbours, in either polarity."""
    image = np.zeros((104, 220, 3), dtype=np.uint8)
    for x, y in ((52, 30), (74, 30), *extra):
        image[y : y + 20, x : x + 18] = 255
        image[y + 2 : y + 18, x + 2 : x + 16] = 0
    return 255 - image if dark else image


@unittest.skipIf(reader is None, "MLX required")
class PanelReaderTests(unittest.TestCase):
    def setUp(self):
        self.old = SimpleNamespace(words=LEGACY, version="glyph31")
        self.new = SimpleNamespace(words=PANEL, version="glyph32")

    def test_checkpoint_variants_have_independent_heads_and_cache(self):
        # Record layer dimensions without allocating a network or opening files.
        self.addCleanup(reader.load.cache_clear)
        reader.load.cache_clear()

        def identity(x):
            return x

        with (
            patch.object(reader.nn, "Conv2d", return_value=identity),
            patch.object(reader.nn, "Linear", return_value=identity) as linear,
            patch.object(reader.Reader, "load_weights", autospec=True) as load_weights,
        ):
            old = reader.load("mock.safetensors")
            self.assertEqual((old.version, old.words), ("glyph31", LEGACY))
            self.assertEqual(linear.call_args.args[-1], 7 + 2)
            new = reader.load("mock.safetensors", expanded=True)
            self.assertEqual((new.version, new.words), ("glyph32", PANEL))
            self.assertEqual(linear.call_args.args[-1], 19 + 2)
            self.assertIsNot(old, new)
            self.assertIs(old, reader.load("mock.safetensors"))
            self.assertIs(new, reader.load("mock.safetensors", expanded=True))
            self.assertEqual(load_weights.call_count, 2)
            self.assertIs(load_weights.call_args_list[0].args[0], old)
            self.assertIs(load_weights.call_args_list[1].args[0], new)

    def test_long_word_fragments_are_not_buttons(self):
        # A ten-pixel whitespace splits the dilated image into separate blobs.
        # Neither the first nor the last two glyphs may become a standalone word.
        for dark in (True, False):
            for extra in [((24, 30),), ((102, 30),), ((102, 30), (124, 30))]:
                with self.subTest(dark=dark, extra=extra):
                    image = strokes(*extra, dark=dark)
                    self.assertTrue(list(reader.proposals(image)))
                    self.assertEqual(list(reader.proposals(image, whole=True)), [])

    def test_wide_glyph_pairs_require_explicit_opt_in(self):
        image = np.zeros((60, 120, 3), dtype=np.uint8)
        for x in (20, 46):
            image[21:35, x : x + 22] = 255
            image[23:33, x + 2 : x + 20] = 0
        for view in (image, 255 - image):
            self.assertEqual(list(reader.proposals(view, whole=True)), [])
            tiles = list(reader.proposals(view, whole=True, wide=True))
            self.assertEqual(len(tiles), 1)
            self.assertEqual(tiles[0][0].shape, (20, 40, 2))
        with self.assertRaises(ValueError):
            reader.load("unused", wide=True)

    def test_wide_guard_rejects_three_glyphs_and_solid_runs(self):
        for n in (1, 3):
            ink = np.zeros((14, 48), dtype=np.uint8)
            for x in range(0, 48, 48 // n):
                ink[:, x : x + 48 // n - 2] = 255
                ink[2:12, x + 2 : x + 48 // n - 4] = 0
            self.assertFalse(reader._two_wide_glyphs(ink))

    def test_real_whitespace_and_other_lines_leave_a_valid_word(self):
        for dark in (True, False):
            for extra in [(), ((114, 30),), ((102, 67),)]:
                with self.subTest(dark=dark, extra=extra):
                    candidates = list(
                        reader.proposals(strokes(*extra, dark=dark), whole=True)
                    )
                    self.assertEqual(len(candidates), 1)
                    self.assertEqual(candidates[0][0].shape, (20, 40, 2))

    def test_fragment_guard_only_applies_to_expanded_reader(self):
        image = strokes((102, 30))
        with patch.object(reader, "classify") as classify:
            self.assertEqual(reader.locate(self.new, image, ["确定"])["确定"][0], 0)
            classify.assert_not_called()
            scores = np.zeros((1, len(LEGACY)))
            scores[0, 0] = 1
            classify.return_value = scores, np.zeros((1, 2))
            self.assertEqual(reader.locate(self.old, image, ["确定"])["确定"][0], 1)
            classify.assert_called_once()

    def test_unknown_labels_and_drag_source_are_not_click_targets(self):
        image = strokes()
        with patch.object(reader, "locate") as locate:
            for model, word in [
                (self.old, "重试"),
                (self.old, "飞船"),
                (self.new, "飞船"),
                (self.new, "重试中"),
                (self.new, "返回首页"),
                (self.new, ""),
            ]:
                self.assertIsNone(reader.action(model, None, image, image, word)[0])
            locate.assert_not_called()

    def test_expanded_destinations_and_drag_source_use_distinct_channels(self):
        image = strokes((152, 30), (174, 30))
        marked = image.copy()
        with (
            patch.object(reader, "classify") as classify,
            patch("button_actor.locate", return_value=(32, 30, 1.0)) as cursor,
        ):
            for word in PANEL[:-1]:
                with self.subTest(word=word):
                    scores = np.zeros((2, len(PANEL)))
                    scores[0, PANEL.index("飞船")] = 1
                    scores[1, PANEL.index(word)] = 1
                    classify.return_value = scores, np.zeros((2, 2))
                    cmd, meta = reader.action(
                        self.new, None, image, marked, word, drag=True
                    )
                    self.assertEqual(meta["reader"], "glyph32")
                    self.assertEqual(cmd, dict(act=True, dx=40, dy=10, drag=[100, 0]))
                    self.assertIs(cursor.call_args.args[1], marked)

    def test_expanded_click_ignores_weak_lookalike(self):
        image = strokes((152, 30), (174, 30))
        scores = np.zeros((2, len(PANEL)))
        scores[:, PANEL.index("重连")] = (0.49, 0.999)
        scores[0, PANEL.index("连接")] = 0.999
        with (
            patch.object(reader, "classify", return_value=(scores, np.zeros((2, 2)))),
            patch("button_actor.locate", return_value=(180, 34, 1.0)),
        ):
            cmd, info = reader.action(self.new, None, image, image, "重连")
            self.assertEqual(cmd, dict(act=True, dx=-8, dy=6, drag=None))
            self.assertEqual(info["reader"], "glyph32")

    def test_ambiguous_or_weak_target_abstains_before_cursor_lookup(self):
        image = strokes((152, 30), (174, 30))
        with (
            patch.object(reader, "classify") as classify,
            patch("button_actor.locate") as cursor,
        ):
            for first, second, rival in [
                (0.999, 0.999, 0),
                (0.999, 0.501, 0),
                (0.999, 0, 1),
                (0.994, 0, 0),
            ]:
                with self.subTest(first=first, second=second, rival=rival):
                    scores = np.zeros((2, len(PANEL)))
                    scores[:, PANEL.index("重连")] = (first, second)
                    scores[0, PANEL.index("连接")] = rival
                    classify.return_value = scores, np.zeros((2, 2))
                    cmd, info = reader.action(self.new, None, image, image, "重连")
                    self.assertIsNone(cmd)
                    self.assertEqual(info["reason"], "low_word_confidence")
            cursor.assert_not_called()

    def test_excessive_or_empty_candidates_skip_inference(self):
        image = strokes()
        tile = next(reader.proposals(image))
        with (
            patch.object(reader, "proposals") as proposals,
            patch.object(reader, "classify") as classify,
        ):
            for count in (0, 193):
                proposals.return_value = [tile] * count
                self.assertEqual(
                    reader.locate(self.new, image, ["设置"]), {"设置": (0, 0, 0)}
                )
            classify.assert_not_called()


if __name__ == "__main__":
    unittest.main()
