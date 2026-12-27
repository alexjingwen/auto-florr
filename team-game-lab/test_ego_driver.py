import io
import subprocess
import threading
import unittest
import urllib.request
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

import ego_driver
import mc_server
import webui_server


class BrowserTests(unittest.TestCase):
    def test_bundled_games_serve_from_separate_ports(self):
        with ego_driver.local_page("dock") as first, ego_driver.local_page("target") as second:
            self.assertNotEqual(first.split("/")[2], second.split("/")[2])
            with urllib.request.urlopen(first, timeout=2) as response:
                self.assertIn("星港", response.read().decode())

    def test_external_url_never_uses_local_strategy(self):
        self.assertFalse(ego_driver.is_bundled("lights", "https://example.org/", "team"))

    def test_browser_results_and_cleanup(self):
        for output in ("stdout", "stderr"):
            result = subprocess.CompletedProcess([], 0, stdout="", stderr="")
            setattr(result, output, 'WEB_RESULT {"game":"dock","steps":8,"score":8}\n')
            with patch.object(ego_driver, "available", return_value=True), \
                    patch.object(subprocess, "run", return_value=result) as run, \
                    redirect_stdout(io.StringIO()) as report:
                rc = ego_driver.run("custom", "https://example.org/", 8, "team", {})
            self.assertEqual(rc, 0)
            self.assertIn('"score":8', report.getvalue())
            self.assertIn("task.finish", run.call_args.kwargs["input"])

    def test_empty_result_is_failure(self):
        with patch.object(ego_driver, "available", return_value=True), \
                patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")):
            self.assertNotEqual(ego_driver.run("custom", "https://example.org/", 1, "team", {}), 0)


class LifecycleTests(unittest.TestCase):
    def test_stop_discards_late_model_results(self):
        ui = object.__new__(webui_server.Backend)
        ui.proc_lock = threading.Lock()
        ui.proc = None
        ui.auto_loop = ui.mc_loop = False
        ui.log, ui.q, ui._run_bg = Mock(), Mock(), Mock()
        cmd = ["python", "desktop_play.py"]
        with patch.object(webui_server.core, "service_health", return_value={"loaded": True}):
            ui._wait_for_model(cmd, "local")
            old = ui.q.put.call_args.args[0]
            self.assertFalse(ui.start_play({})["ok"])
            self.assertTrue(ui.stop_command()["ok"])
            ui._wait_for_model(cmd, "local")
            new = ui.q.put.call_args.args[0]
        ui.q.get.side_effect = [old, new, StopIteration()]
        with self.assertRaises(StopIteration):
            ui._pump()
        ui._run_bg.assert_called_once()
        self.assertIs(ui._run_bg.call_args.args[2], ui._pending_play)
        # 就绪通知已处理，但工作线程还没创建子进程时仍可停止。
        self.assertTrue(ui.stop_command()["ok"])
        with patch.object(subprocess, "Popen") as spawn:
            ui._worker(*ui._run_bg.call_args.args)
            spawn.assert_not_called()

    def test_shared_server_is_not_stopped(self):
        ui = object.__new__(webui_server.Backend)
        ui._kill_proc = Mock(return_value=False)
        ui._started_mc_pid = None
        with patch.object(webui_server.core, "run_json") as invoke:
            ui._remember_mc_start({"ok":True, "reused":True, "status":{"pid":11}})
            ui.shutdown_cleanup()
            invoke.assert_not_called()
            ui._remember_mc_start({"ok":True, "reused":False, "status":{"pid":22}})
            ui.shutdown_cleanup()
            invoke.assert_called_once_with(webui_server.core.MC_SERVER, "stop", "--expected-pid", "22", timeout=15)

    def test_replacement_server_survives_shutdown(self):
        with patch.object(mc_server, "managed_pid", return_value=123), patch.object(mc_server.os, "killpg") as kill:
            self.assertFalse(mc_server.stop(expected_pid=122)["stopped"])
            kill.assert_not_called()
