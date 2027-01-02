import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from background_games import BackgroundGames


class BackgroundTests(unittest.TestCase):
    def setUp(self):
        # These tests run a stub process. Resource gating has its own tests.
        capacity = patch('background_games.resource_issue', return_value='')
        capacity.start()
        self.addCleanup(capacity.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        driver = Path(folder.name) / "driver.py"
        driver.write_text("""
import json,sys,time
game = sys.argv[2]
if game == 'target':
    print('[error] offline')
    sys.exit(1)
if game == 'mine':
    time.sleep(25)
time.sleep(.06)
print('WEB_RESULT ' + json.dumps(dict(game=game, inputs=3, score=7)))
""")
        self.pool = BackgroundGames(sys.executable, driver, folder.name, os.environ, .08)
        self.addCleanup(self.pool.shutdown)
        mock = patch('ego_driver.available',return_value=True)
        mock.start()
        self.addCleanup(mock.stop)

    def wait_for(self, game, check):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            j = next(j for j in self.pool.snapshot()["jobs"] if j["game"] == game)
            if check(j):
                return j
            time.sleep(.01)
        self.fail(str(j))

    def start(self, game):
        return self.pool.control(dict(game=game, action="start"))

    def test_isolation_resume_and_stop(self):
        first, second = self.start("dock"), self.start("mine")
        self.assertTrue(self.pool.control(dict(first, game="dock", action="pause"))["ok"])
        paused = self.wait_for("dock", lambda j: j["state"] == "paused")
        self.assertTrue(self.pool.control(dict(second, game="mine", action="stop"))["ok"])
        self.wait_for("mine", lambda j: j["state"] == "stopped")
        self.pool.control(dict(first, game="dock", action="resume"))
        j = self.wait_for("dock", lambda j: j["rounds"] > paused["rounds"])
        self.assertEqual(j["inputs"], j["rounds"] * 3)
        self.assertEqual(j["result"]["score"], 7)
        self.pool.control(dict(action="stopAll"))
        self.wait_for("dock", lambda j: j["state"] == "stopped")
        self.assertTrue(self.start("dock")["ok"])
        self.assertFalse(self.pool.control(dict(first, game="dock", action="stop"))["ok"])

    def test_limits_and_exit(self):
        for game in ("custom","fps","g2048",None):
            self.assertFalse(self.start(game)["ok"])
        for game in ("dock","mine","runner"):
            self.assertTrue(self.start(game)["ok"])
        self.assertFalse(self.start("mine")["ok"])
        self.assertFalse(self.start("coord")["ok"])
        self.pool.shutdown()
        self.assertTrue(all(j["state"] == "stopped" for j in self.pool.snapshot()["jobs"]))
        self.assertFalse(self.start("coord")["ok"])

    def test_failure_does_not_stop_peer(self):
        self.start("target")
        self.start("coord")
        failed = self.wait_for("target", lambda j: j["state"] == "failed")
        self.assertIn("offline", failed["error"])
        self.wait_for("coord", lambda j: j["rounds"] >= 2)
        self.assertTrue(self.pool.control(dict(failed, action="dismiss"))["ok"])

    def test_watch_start_refresh_and_release(self):
        script = Path(self.pool.cwd)/'team_ego.py'
        script.write_text("""import sys,time,json
assert sys.argv[1:] == ['--watch','--roles','2']
print(json.dumps(dict(states=dict(A='playing',B='lobby'), updated=int(time.time()))),flush=True)
sys.stdin.read()
""")
        root = Path(self.pool.cwd)
        (root/'modelscope-env/bin').mkdir(parents=True)
        (root/'modelscope-env/bin/python').symlink_to(sys.executable)
        with patch('background_games.Path.home',return_value=root):
            self.assertTrue(self.pool.control(dict(action='watchFlorr'))['ok'])
            self.assertFalse(self.pool.control(dict(action='watchFlorr'))['ok'])
            for _ in range(100):
                if self.pool.snapshot()['florr']['mode']=='live':
                    break
                time.sleep(.02)
            self.assertEqual(self.pool.snapshot()['florr']['mode'],'live')
            self.assertEqual(self.pool.snapshot()['florr']['states']['B'],'lobby')
            self.pool.latest['updated'] -= 20
            self.assertEqual(self.pool.snapshot()['florr']['mode'],'stale')
            self.assertTrue(self.pool.control(dict(action='unwatchFlorr'))['ok'])
            self.pool.watch_thread.join(2)
            self.assertEqual(self.pool.snapshot()['florr']['mode'],'off')
