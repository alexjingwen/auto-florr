"""Integration tests requiring the installed planning and visual modules."""

import unittest
from unittest.mock import patch, Mock
from cooperate49 import CooperativePolicy, verify
from strategy49 import semantic_options, command
import actor_priority


class Local(unittest.TestCase):
    def setUp(self):
        self.vision = Mock()
        self.bridge = CooperativePolicy(self.vision)

    @patch("cooperate49.growth.read")
    @patch("cooperate49.decide")
    def test_urgent_before_review(self, model, read):
        r = self.bridge.review("no_image", current={"hp": 0.50}, previous={"hp": 0.69})
        self.assertTrue(r["local_goal"]["urgent"])
        self.assertIsNone(r["pair"])
        model.assert_not_called()
        read.assert_not_called()

    def test_interrupt_stale_order(self):
        d = {"pair": ("something", "goal")}
        q = self.bridge.step(None, [], d, current={"hp": 0.21})
        self.assertTrue(q["local_goal"]["urgent"])
        self.assertIsNone(q["packet"])
        self.vision.infer.assert_not_called()

    def test_without_danger(self):
        self.assertFalse(actor_priority.danger("florr", {"hp": 0.6}, {"hp": 0.6}))
        self.assertEqual(self.bridge.step(None, [], dict(pair=None))["packet"], None)
        self.vision.infer.assert_not_called()

    def test_targets(self):
        obs = {"main": ["Unusual-刺"], "talentButton": True, "bagButton": True}
        info, ops, sources, targets = semantic_options(obs)
        self.assertIn("查看", ops)
        self.assertIn("天赋", sources)
        self.assertNotIn("talentButton", info)
        self.assertNotIn("拖动", ops)
        self.assertIsNone(command(dict(intent="查看说明")))
        self.assertIsNone(command(dict(intent="暂缓")))

    def test_lost_target(self):
        self.vision.meta = dict(labels=["p"])
        self.assertEqual(
            self.bridge.step(None, [], dict(pair=("p", "q")))["status"], "unseen_label"
        )
        self.vision.infer.assert_not_called()

    def test_transition(self):
        plan = {"intent": "查看", "source": "天赋"}
        self.assertEqual(
            verify(plan, {"scene": "a"}, {"scene": "a", "panel": "talents"}),
            "confirmed",
        )
        self.assertEqual(
            verify(plan, {"scene": "a"}, {"scene": "b", "panel": "talents"}),
            "unverified",
        )
        self.assertEqual(
            verify(plan, {"scene": "a"}, {"scene": "a", "panel": "craft"}), "unverified"
        )


if __name__ == "__main__":
    unittest.main()
