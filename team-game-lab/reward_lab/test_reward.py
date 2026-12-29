import unittest
from reward import IDLE, decisions, reward, is_idle, parse_action

CLICK = IDLE.replace("<|action_sep|>", "<|action_sep|> LB", 1)
MOVE = IDLE.replace("0 0 0", "16 -9 0")
SCROLL = IDLE.replace("0 0 0", "0 0 1")
KEY = CLICK.replace("LB", "W")


class RewardTest(unittest.TestCase):
    def test_idle_only_when_required(self):
        for target in (CLICK, MOVE, SCROLL, KEY):
            self.assertEqual(reward(target, IDLE), -1)
            self.assertEqual(reward(target, target), 1)

    def test_missing_and_wait(self):
        self.assertEqual(reward(IDLE, IDLE), 1)
        self.assertLess(reward(IDLE, CLICK), 0)
        self.assertLess(reward(IDLE, MOVE), 0)

    def test_no_random_action_bonus(self):
        self.assertLess(reward(KEY, CLICK), reward(KEY, IDLE))

    def test_unobserved(self):
        self.assertIsNone(reward(None, IDLE))

    def test_invalid_is_not_idle(self):
        self.assertEqual(reward(IDLE, ""), -2)
        self.assertEqual(reward(CLICK, {}), -2)

    def test_spacing(self):
        self.assertEqual(reward(CLICK, CLICK.replace(" LB", "LB")), 1)

    def test_non_keyboard(self):
        self.assertFalse(is_idle(parse_action(MOVE)))
        self.assertFalse(is_idle(parse_action(SCROLL)))

    def test_short_and_full(self):
        short = IDLE.replace("<|action_sep|>" * 6, "<|action_sep|>")
        self.assertEqual(reward(IDLE, short), 1)
        self.assertEqual(reward(MOVE, short), -1)

    def test_opportunities(self):
        a = list(range(14))
        self.assertEqual(
            [x for x, _ in decisions(a, a, False)], [1, 3, 5, 7, 8, 9, 10, 11, 12]
        )
        for i in [1, 2, 3, 4, 5, 7, 12]:
            b = a[:i] + [42] + a[i:]
            self.assertEqual(decisions(b, a, True), [(i, i)])

    def test_contradiction(self):
        with self.assertRaises(ValueError):
            decisions([1], [1], True)
        with self.assertRaises(ValueError):
            decisions([2], [1], False)


if __name__ == "__main__":
    unittest.main()
