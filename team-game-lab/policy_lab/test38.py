"""不运行大模型、外部服务或游戏的回归检查。"""

import unittest
from unittest.mock import patch, Mock
from collections import Counter
import numpy as np
import env38  # noqa:F401
from proposal38 import interpret, quoted
from samples34 import packet
from judge import decode
from policies38 import choose, fast_agreement
from pref38 import check_gradient
from audit38 import points
from blind38 import tasks
from audit37 import activity
from ocr38 import select_word, Verified
from votes38 import consensus
from predict38 import predict


class PolicyTests(unittest.TestCase):
    def command(self, text, origin=(210, 340)):
        return decode(interpret(text, (500, 1000, 3), origin))

    def test_pure_click_and_drag(self):
        for op, n in (("MOVE", 0), ("CLICK", 1), ("DRAG", 6)):
            cmd = self.command(op + " 220 700")
            self.assertEqual((cmd["dx"], cmd["dy"]), (10, 10))
            self.assertEqual(sum(bool(x) for x in cmd["keys"]), n)
        self.assertEqual(self.command("CLICK 750 850", None), decode(packet()))

    def test_keys(self):
        self.assertEqual(self.command("HOLD Shift+W")["keys"], [["Shift", "w"]] * 6)
        self.assertEqual(self.command("TAP 6")["keys"][0], ["6"])
        self.assertEqual(
            self.command("DOUBLE LB")["keys"], [["LB"], [], [], ["LB"], [], []]
        )
        self.assertEqual(self.command("SCROLL DOWN")["wheel"], -1)
        self.assertEqual(self.command("WAIT"), decode(packet()))

    def test_reject(self):
        for text in (
            "",
            "TAP Ctrl+W",
            "HOLD Alt+F4",
            "WAIT and tap",
            "DRAG -4 20",
            "MOVE 1000 2",
            "CLICK 1 4;",
            "TAP A\nTAP B",
        ):
            self.assertIsNone(self.command(text))

    def test_single_target(self):
        self.assertEqual(quoted("单击「确定」按钮。"), "确定")
        self.assertIsNone(quoted("对比「继续」和「开始」按钮之后单击。"))

    def test_votes(self):
        self.assertIsNone(consensus([(0.999, 2, 2)]))
        self.assertIsNone(consensus([(0.999, 2, 2), (0.999, 93, 3)]))
        self.assertEqual(consensus([(0.999, 2, 2), (1, 4, 4)]), (3.0, 3.0))

    def test_ocr_disagreement(self):
        row = dict(x=0.2, y=0.3, w=0.2, h=0.2, text="设置", conf=1.0)

        def select(items, fast=None):
            return select_word(items, "设置", (100, 100, 3), fast)[1]

        self.assertEqual(select([row]), "ocr")
        self.assertEqual(select([dict(row, conf=0.3)]), "missing")
        self.assertEqual(select([row, row], (30, 40)), "duplicate")
        self.assertEqual(select([dict(row, text="设置中")], (30, 40)), "conflict")
        self.assertEqual(select([dict(row, text="安置")], (30, 40)), "conflict")
        self.assertEqual(select([row], (88, 90)), "disagree")

    def test_optional_ocr(self):
        im = np.zeros((100, 100, 3), dtype=np.uint8)
        reader = Verified.__new__(Verified)
        reader.conditional = True
        reader.net = None
        reader.ocr = Mock(
            return_value=[dict(text="保存", conf=1.0, x=0.4, y=0.4, w=0.2, h=0.2)]
        )
        reader.reader = Mock(words=["other", "source"])
        reader.n = 1
        with (
            patch("ocr38.isolate36.action") as action,
            patch("ocr38.isolate36.locate", return_value=(5.0, 7.0, 1.0)),
        ):
            action.return_value = (dict(act=True, dx=1, dy=2), dict(reason="predicted"))
            self.assertEqual(reader(im, im, "保存")["dx"], 1)
            action.return_value = (None, dict(reason="pointer_rejected"))
            self.assertFalse(reader(im, im, "保存")["act"])
            reader.ocr.assert_not_called()
            action.return_value = (None, dict(reason="unknown_label"))
            out = reader(im, im, "保存")
            self.assertTrue(out["act"])
            self.assertEqual((out["dx"], out["dy"]), (45, 43))
            reader.ocr.assert_called_once()

    def test_cascade(self):
        raw = dict(dpo=packet("A"), kernel=packet("D"), grpo=packet())
        self.assertFalse(fast_agreement(raw))
        raw["kernel"] = raw["dpo"]
        self.assertTrue(fast_agreement(raw))
        self.assertEqual(
            choose(raw, dict(raw=packet(), branch="reader", glyph=packet()))["cascade"],
            packet(),
        )
        self.assertFalse(fast_agreement(dict(kernel=packet(), dpo=packet())))
        click = packet("LB", 10, 40)
        self.assertFalse(fast_agreement(dict(kernel=click, dpo=click)))

    def test_snapshot_cli(self):
        im = np.zeros((100, 100, 3), dtype=np.uint8)
        with patch("predict38.structured", return_value=dict(raw="", branch="planner")):
            self.assertEqual(predict(None, im, "前进")["status"], "invalid")
        with self.assertRaises(ValueError):
            predict(None, im, " ")

    def test_score(self):
        self.assertGreater(points(Counter(hit=1)), points(Counter(idle=1)))
        self.assertGreater(points(Counter(idle=1)), points(Counter(wrong=1)))
        self.assertGreater(points(Counter(wait=1)), points(Counter(unwanted=1)))

    def test_frozen_population(self):
        cases = tasks()
        self.assertEqual(len(set(r["seed"] for r in cases)), 150)
        self.assertEqual(sum(activity(r) for r in cases), 109)

    def test_dpo(self):
        self.assertLess(check_gradient(), 1e-6)


if __name__ == "__main__":
    unittest.main()
