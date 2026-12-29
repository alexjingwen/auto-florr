"""边界条件。测试不使用游戏运行状态、已训练权重或本机大模型服务。"""

import unittest
from unittest.mock import patch

import numpy as np
from lab36 import NOVEL, tasks

# 下列项目模块依赖 lab36 初始化的路径。
from judge import decode

from assist36 import fallback
from decisions36 import click, project
from isolate36 import isolate
from query36 import goal_word
from refine36 import innermost
from regions36 import parse, select


class TestCandidates(unittest.TestCase):
    def setUp(self):
        self.boxes = [(14, 32, 94, 34), (303, 108, 50, 24)]
        self.im = np.zeros((196, 384, 3), np.uint8)

    def test_whole_word(self):
        self.assertIsNone(select(self.boxes, dict(A="确认", B="已确定"), "确定"))
        self.assertEqual(
            select(self.boxes, dict(B="确定", A="确定中"), "确定"), (328, 120)
        )
        self.assertIsNone(select(self.boxes, dict(B="确定", A="确定"), "确定"))

    def test_bad_output(self):
        for bad in ['{"A":"确定","A":"确定"}', "[1,2]", '{"A":"确认"', "null"]:
            with self.assertRaises(ValueError):
                parse(bad)
        with self.assertRaises(ValueError):
            select(self.boxes, dict(A="确定"), "确定")
        with self.assertRaises(ValueError):
            project(["66", 30], 350, 300)
        self.assertIsNone(decode(""))

    def test_nested_panel(self):
        self.assertEqual(innermost(self.boxes + [(0, 0, 380, 168)]), self.boxes)

    def test_no_coordinates(self):
        rows = tasks()
        self.assertEqual(len(set(r["seed"] for r in rows)), 168)
        self.assertEqual(len(set(r["scene"] for r in rows)), 26)
        menus = [s for s in rows if goal_word(s["goal"])]
        self.assertEqual(len(menus), 72)
        self.assertEqual(sum(r["icon"] in NOVEL for r in menus), 36)
        for word in set(r["icon"] for r in menus):
            self.assertEqual(len(set(r["goal"] for r in menus if r["icon"] == word)), 1)
        self.assertFalse(any(ch.isdigit() for r in menus for ch in r["goal"]))

    def test_missing_or_unrelated_overlays(self):
        self.assertIsNone(isolate(self.im, self.im))
        self.assertIsNone(isolate(self.im, 255 - self.im))
        marked = self.im.copy()
        marked[22:35, 32:44] = 255
        self.assertIsNotNone(isolate(self.im, marked))
        marked[100:115, 186:198] = 255
        self.assertIsNone(isolate(self.im, marked))

    def test_unsafe_instruction_never_reaches_packet(self):
        with (
            patch("assist36.locate", return_value=(25, 40, 1)),
            patch("assist36.color_boxes", return_value=self.boxes),
            patch(
                "assist36.ask",
                return_value={"answer": '{"A":"确定","B":"确认","cmd":"Alt+F4"}'},
            ) as client,
        ):
            cmd, info = fallback(None, self.im, self.im, "确定")
            self.assertIsNone(cmd)
            self.assertEqual(info["reason"], "invalid_transcript")
            self.assertNotIn("确定", client.call_args.args[1])
            client.return_value = {"answer": '{"A":"确定","B":"确认"}'}
            cmd, _ = fallback(None, self.im, self.im, "确认")
            self.assertEqual(cmd, dict(act=True, dx=303, dy=80, drag=None))

    def test_deduplicate_boxes(self):
        from fused36 import more_boxes

        first = [[12, 14, 140, 45]]
        colors = [[11, 16, 143, 45], [100, 231, 141, 48]]
        self.assertEqual(more_boxes(first, colors), first + [colors[-1]])
        self.assertEqual(len(first), 1)

    def test_relative_only(self):
        self.assertEqual(decode(click((84, 120), (96, 139)))["dx"], -12)
        self.assertFalse(any(decode(click(None, (84, 120)))["keys"]))


if __name__ == "__main__":
    unittest.main()
