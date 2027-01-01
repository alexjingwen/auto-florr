"""Model-selected placement modifiers must survive revalidation without fallback."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch, Mock
import team_mc as mc
import policy56


class Offers(TestCase):
    def setUp(self):
        item = dict(
            kind="place",
            name="example_block",
            at=dict(x=1, y=1, z=1),
            baseBlock="support",
        )
        self.s = dict(
            gameMode="survival",
            health=14,
            life=1,
            inventory=[["example_block", 2]],
            options=[item, dict(item, sneak=True)],
        )
        self.r = mc.planning_offers(self.s)
        self.bot = Mock()
        self.bot.perform.side_effect = lambda i: i

    def call(self, change=None, alt=True):
        new = deepcopy(self.s)
        if change:
            change(new)
        self.bot._request.return_value = {"data": new}
        name = next(k for k in self.r if k.startswith("潜行") == alt)
        with patch.object(mc.team_runtime, "check_memory"):
            return mc.verified_interaction(
                self.bot, self.s, dict(task="play", text=name, route=self.r[name])
            )

    def test_unique(self):
        self.assertEqual(len(self.r), 2)
        self.assertEqual(len(policy56.display(self.r, "机动")), 5)
        self.assertEqual(self.call(), 1)
        self.assertEqual(self.call(alt=False), 0)

    def test_refresh(self):
        self.assertEqual(self.call(lambda s: s["options"].reverse()), 0)

    def test_no_downgrade(self):
        self.assertIsNone(self.call(lambda s: s["options"].pop()))
        self.bot.perform.assert_not_called()

    def test_changed_support(self):
        self.assertIsNone(
            self.call(lambda s: s["options"][1].update(baseBlock="new_surface"))
        )
        self.bot.perform.assert_not_called()

    def test_respawn(self):
        self.assertIsNone(self.call(lambda s: s.update(life=2)))
        self.bot.perform.assert_not_called()
