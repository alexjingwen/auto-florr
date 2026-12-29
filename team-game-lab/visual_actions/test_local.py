"""Small CPU-side checks, with an optional existing MLX installation for imports."""

import json
import sys
import unittest
from pathlib import Path

from link_model import queries, roles, goal
import actual
import play


class Tests(unittest.TestCase):
    def test_puzzle_prompts(self):
        for name in ("puzzles.json", "line.json"):
            for r in json.loads((Path("board") / name).read_text()):
                a, b = queries(r["goal"])
                self.assertEqual(roles[a] + "吃" + roles[b], r["goal"])
                self.assertRegex(r["goal"], r"^[黑白][车马象后兵]吃[黑白][车马象后兵]$")
        with self.assertRaises(ValueError):
            queries("点击目标 1 2")
        self.assertEqual(queries(goal("dock")), queries(goal("harbor")))
        self.assertEqual(queries(goal("target")), queries(goal("switch")))

    def test_no_demonstrator(self):
        actual.check()
        sys.modules["chess_demo"] = None
        try:
            with self.assertRaises(RuntimeError):
                actual.check()
        finally:
            del sys.modules["chess_demo"]

    def test_local_files(self):
        for name, path in play.files.items():
            self.assertTrue(path.is_file(), name)
        with self.assertRaises(ValueError):
            play.run("../outside", [["chess", 1, 0, "drag"]])


if __name__ == "__main__":
    unittest.main()
