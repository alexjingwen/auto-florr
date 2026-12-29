"""只运行临时假驱动，任何测试均不连接服务器。"""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

import background_games as bg
import mc_stats
from webui_server import Backend


DRIVER = '''
import json, os, sys
from pathlib import Path
log = Path("observations")
n = len(log.read_text().splitlines()) if log.exists() else 0
with log.open("a") as out:
    print(os.environ["AUTOPLAY_GAME_HISTORY"], file=out)
reply = json.loads(Path("script.json").read_text())[n]
if isinstance(reply, str):
    print("[error]", reply)
    sys.exit(1)
print("WEB_RESULT " + json.dumps(reply))
'''
GOOD = {"game": "minecraft", "inputs": 3, "score": "1.5"}
TIMEOUT = "TimeoutError: 等待 Mineflayer bridge 响应超时"


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.save = self.root / "checkpoint"
        (self.root / "team_mc.py").write_text(DRIVER)
        for setting in (patch.object(bg, "resource_issue", return_value=""),
                        patch.object(bg, "MC_RETRY_DELAYS", (.025, .04))):
            setting.start()
            self.addCleanup(setting.stop)
        self.pool = self.new_pool()

    def new_pool(self):
        pool = bg.BackgroundGames(sys.executable, self.root / "driver.py", self.root,
                                  os.environ, .025, checkpoint=self.save)
        self.addCleanup(pool.shutdown)
        return pool

    def begin(self, records):
        (self.root / "script.json").write_text(json.dumps(records))
        return self.pool.control(dict(action="start", game="minecraft", roles=2, steps=4))["id"]

    def jobs(self):
        with patch("florr_status.snapshot", return_value=None):
            return self.pool.snapshot()["jobs"]

    def until(self, condition):
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            job, = self.jobs()
            if condition(job):
                return job
            time.sleep(.01)
        self.fail(str(job))

    def control(self, action, job_id):
        return self.pool.control(dict(game="minecraft", id=job_id, action=action))

    def history(self):
        return [json.loads(line)["recent"] for line in
                (self.root / "observations").read_text().splitlines()]

    def backend(self):
        ui = object.__new__(Backend)
        ui.background = self.pool
        ui.proc_lock = threading.RLock()
        ui.mc_host, ui.mc_port = "localhost", "25565"
        ui.mc_loop, ui._loop_kind = False, None
        ui.mc_server_action = Mock(return_value=dict(ok=True))
        return ui

    def test_only_current_mc_row_can_reset_saved_progress(self):
        ui = self.backend()
        (self.root / "script.json").write_text(json.dumps([GOOD, "end", "end"]))
        start = dict(action="start", game="minecraft")
        # 首次启动无需 ID，已有进度时必须明确选择当前记录。
        old = ui.background_control(start)["id"]
        self.until(lambda j: j["state"] == "failed")
        saved = self.save.read_bytes()
        ui.mc_server_action.reset_mock()
        for request in (start, dict(start, id="stale")):
            self.assertFalse(ui.background_control(request)["ok"])
            self.assertFalse(self.pool.control(request)["ok"])
        ui.mc_server_action.assert_not_called()
        self.assertEqual(self.save.read_bytes(), saved)
        current = ui.background_control(dict(start, id=old, roles=3))["id"]
        job = self.until(lambda j: j["state"] == "failed")
        self.assertNotEqual(old, current)
        self.assertEqual((job["rounds"], job["inputs"], job["roles"]), (0, 0, 3))
        self.assertTrue(self.control("dismiss", current)["ok"])
        self.assertFalse(ui.background_control(dict(start, id=current))["ok"])
        ui.mc_server_action.assert_called_once()
        self.assertFalse(self.save.exists())

    def test_bad_launch_parameters_do_not_start_server(self):
        ui = self.backend()
        start = dict(action="start", game="minecraft")
        for data in (dict(start, roles=True), dict(start, steps=0), dict(start, action="retry")):
            self.assertFalse(ui.background_control(data)["ok"])
        ui.mc_port = "invalid"
        self.assertFalse(ui.background_control(start)["ok"])
        ui.mc_server_action.assert_not_called()
        self.assertFalse(self.pool.minecraft_active())

    def test_dismiss_while_server_starts_invalidates_old_row(self):
        old = self.begin([GOOD, "end"])
        self.until(lambda j: j["state"] == "failed")
        ui = self.backend()
        ui.mc_server_action.side_effect = lambda *_: self.control("dismiss", old)
        with patch("background_games.threading.Thread") as thread:
            self.assertFalse(ui.background_control(dict(action="start", game="minecraft", id=old))["ok"])
            thread.assert_not_called()
        self.assertFalse(self.jobs())
        self.assertFalse(self.save.exists())

    def test_stop_all_cancels_pending_retry_without_losing_checkpoint(self):
        old = self.begin([GOOD, "end", "end"])
        self.until(lambda j: j["state"] == "failed")
        saved = self.save.read_bytes()
        ui = self.backend()
        retry = dict(action="retry", game="minecraft", id=old)

        def while_starting(*args):
            self.assertTrue(self.pool.minecraft_active())
            self.assertTrue(self.pool.snapshot()["mcStarting"])
            self.assertFalse(ui.background_control(retry)["ok"])
            self.assertTrue(ui.background_control(dict(action="stopAll"))["ok"])
            self.assertFalse(self.pool.snapshot()["mcStarting"])
            return dict(ok=True)

        ui.mc_server_action.side_effect = while_starting
        with patch("background_games.threading.Thread") as thread:
            self.assertFalse(ui.background_control(retry)["ok"])
            thread.assert_not_called()
        self.assertFalse(self.pool.minecraft_active())
        self.assertEqual(self.save.read_bytes(), saved)
        ui.mc_server_action.side_effect = None
        self.assertTrue(ui.background_control(retry)["ok"])
        job = self.until(lambda j: j["state"] == "failed")
        self.assertEqual((job["rounds"], job["inputs"]), (1, 3))

    def test_late_start_cannot_replace_newer_launch_or_use_changed_port(self):
        ui = self.backend()
        start = dict(action="start", game="minecraft")

        def change_port(*args):
            ui.mc_port = "25566"
            return dict(ok=True)

        def replace_launch(*args):
            self.pool.control(dict(action="stopAll"))
            self.new_ticket, error = self.pool.prepare_mc_start(start, 25566)
            self.assertFalse(error)
            return dict(ok=True)

        with patch("background_games.threading.Thread") as thread:
            ui.mc_server_action.side_effect = [dict(ok=False, error="模拟失败")]
            self.assertFalse(ui.background_control(start)["ok"])
            self.assertFalse(self.pool.minecraft_active())
            ui.mc_server_action.side_effect = change_port
            self.assertFalse(ui.background_control(start)["ok"])
            self.assertFalse(self.pool.minecraft_active())
            ui.mc_server_action.side_effect = replace_launch
            self.assertFalse(ui.background_control(start)["ok"])
            self.assertTrue(self.pool.minecraft_active())
            self.pool.release_mc_start(self.new_ticket)
            self.assertFalse(self.pool.minecraft_active())
            ui.mc_server_action.side_effect = lambda *_: self.pool.shutdown() or dict(ok=True)
            self.assertFalse(ui.background_control(start)["ok"])
            thread.assert_not_called()
        self.assertFalse(self.jobs())
        self.assertFalse(self.save.exists())

    def test_timeout_preserves_progress_and_success_resets_budget(self):
        job_id = self.begin([GOOD, TIMEOUT, "timed out", GOOD, TIMEOUT, GOOD, "fatal"])
        job = self.until(lambda j: j["state"] == "failed")
        self.assertEqual((job["id"], job["rounds"], job["inputs"]), (job_id, 3, 9))
        self.assertIn("fatal", job["error"])
        self.assertEqual([len(x) for x in self.history()], [0, 1, 1, 1, 2, 2, 3])

    def test_timeout_limit_and_explicit_restart(self):
        old = self.begin([GOOD] + [TIMEOUT]*3 + [GOOD, "end"])
        self.until(lambda j: j["state"] == "failed")
        self.assertEqual(len(self.history()), 4)
        self.assertEqual(set(json.loads(self.save.read_text())),
                         {"version","roles","steps","rounds","inputs","port"})
        self.pool.shutdown()
        self.pool = self.new_pool()
        job, = self.jobs()
        self.assertEqual(job["state"], "stopped")
        self.assertFalse(self.pool.minecraft_active())
        self.assertFalse(self.control("retry", old)["ok"])
        self.pool.mc_port += 1
        self.assertFalse(self.control("retry", job["id"])["ok"])
        self.pool.mc_port -= 1
        result = self.control("retry", job["id"])
        self.assertTrue(result["ok"])
        self.assertNotEqual(job["id"], result["id"])
        self.assertFalse(self.control("stop", job["id"])["ok"])
        done = self.until(lambda j: j["state"] == "failed")
        self.assertEqual((done["rounds"],done["inputs"],done["roles"],done["steps"]), (2,6,2,4))
        self.assertEqual(self.history()[4], [])
        self.assertTrue(self.control("dismiss", done["id"])["ok"])
        self.assertFalse(self.save.exists())

    def test_pause_then_stop_during_backoff(self):
        with patch.object(bg, "MC_RETRY_DELAYS", (60,)):
            job_id = self.begin([TIMEOUT, GOOD])
            self.until(lambda j: "重新观测" in j["error"])
            self.assertTrue(self.control("pause", job_id)["ok"])
            self.until(lambda j: j["state"] == "paused")
            self.assertTrue(self.control("stop", job_id)["ok"])
            self.until(lambda j: j["state"] == "stopped")
            self.assertEqual(self.history(), [[]])

    def test_malformed_result_is_not_retried_or_counted(self):
        self.begin([dict(GOOD, inputs=-2), GOOD])
        job = self.until(lambda j: j["state"] == "failed")
        self.assertIn("计数无效", job["error"])
        self.assertEqual(self.history(), [[]])
        self.assertEqual((job["rounds"],job["inputs"]), (0,0))

    def test_bad_checkpoint_is_inert_and_io_failure_visible(self):
        for bad in (b'{',b'[]',b'{"version":1,"roles":true}',b'\xff'):
            self.save.write_bytes(bad)
            self.pool = self.new_pool()
            self.assertFalse(self.jobs())
        self.pool.checkpoint = self.root / "absent" / "checkpoint"
        self.begin([GOOD, "fatal"])
        job = self.until(lambda j: j["state"] == "failed")
        self.assertEqual(job["rounds"], 1)
        self.assertIn("仅保留在内存", job["saveError"])

    def test_resume_statistics_past_bad_lines_and_partial_write(self):
        self.save.write_bytes(b'{"escapes":2,"travel":1}\nnotjson\n[]\n\xff\n'
                              b'{"escapes":1,"travel":NaN}\n{"escapes":0,"travel":2}\n{"es')
        stats = mc_stats.load(self.save, {})
        self.assertEqual(stats, dict(rounds=2, totalTravel=3, totalEscapes=2))
        stats.update(steps=1, parseOk=1, commandsSent=1, escapes=1, travel=.5)
        mc_stats.record(self.save, stats, "12:00", 0)
        self.assertEqual(mc_stats.load(self.save, {}), dict(rounds=3, totalTravel=3.5, totalEscapes=3))
        self.assertEqual([r["travel"] for r in mc_stats.recent(self.save, 2)], [2, .5])
