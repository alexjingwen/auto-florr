from unittest import TestCase
from flash59 import until_next


class Timing(TestCase):
    def test_normal(self):
        self.assertAlmostEqual(until_next([0, 180, 360], 440), 100)

    def test_reserve(self):
        self.assertAlmostEqual(until_next([0, 180, 360], 524), 16)

    def test_short_delay(self):
        self.assertAlmostEqual(until_next([0, 180, 360], 545), -5)

    def test_missed_one(self):
        self.assertAlmostEqual(until_next([0, 180, 360], 560), 160)

    def test_missed_multiple(self):
        self.assertAlmostEqual(until_next([0, 180, 360], 740), 160)

    def test_irregular(self):
        self.assertEqual(until_next([0, 180, 360, 600], 601), 999)
