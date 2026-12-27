#!/usr/bin/env python3
"""AutoPlay 第二轮修复单测：不启动 GUI、不连 MC 服、不触发真实键鼠/截图。"""
import argparse
import json
import queue
import signal
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

import console_app  # noqa: E402
import desktop_play  # noqa: E402
import mc_controller  # noqa: E402


def _mini_app(**overrides):
    """用 object.__new__ 构造最小 App，避免创建 Tk 根窗口。"""
    app = object.__new__(console_app.App)
    app.q = queue.Queue()
    app.proc_lock = threading.Lock()
    app.proc = None
    app.model = None
    app.models = []
    app.mode = "local"
    app._health_busy = False
    app._run_requested = False
    app._pending_play = None
    app.root = mock.Mock()
    app.term = mock.Mock()
    app.term.yview.return_value = (0.0, 1.0)
    app.term.index.return_value = "1.0"
    app.fix_btn = mock.Mock()
    app.run_status = mock.Mock()
    app.health_dot = mock.Mock()
    app.health_title = mock.Mock()
    app.health_sub = mock.Mock()
    app.steps_var = mock.Mock()
    app.steps_var.get.return_value = "3"
    app.controller_var = mock.Mock()
    app.controller_var.get.return_value = "input"
    app.control_var = mock.Mock()
    app.control_var.get.return_value = False
    app.selected_local = None
    app.selected_web = None
    app.checks = [(k, mock.Mock(), mock.Mock(), mock.Mock())
                  for k in ("infer", "browser", "engine", "static")]
    app._refresh_controls = mock.Mock()
    for k, v in overrides.items():
        setattr(app, k, v)
    return app


def _drain(q):
    items = []
    while True:
        try:
            items.append(q.get_nowait())
        except queue.Empty:
            return items


class FakeBridge:
    def __init__(self):
        self.applied = []
        self.stopped = False

    def render_view(self, path):
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"\x89PNG\r\n\x1a\n")
        return {"mode": "schematic", "path": str(p), "reason": None}

    def apply(self, action):
        self.applied.append(action)
        return [{"type":"inputResult"}] if any(action.get("keys_33ms",[])) else []

    def pause(self):
        return self.apply({"keys_33ms": []})

    def stop(self):
        self.stopped = True


def _mc_args(steps=2):
    return argparse.Namespace(mc_host="127.0.0.1", mc_port=25565,
                              mc_username="Bot", steps=steps,
                              allow_control=False, launch=False)


MC_GAME = {"id": "minecraft:test", "name": "MC", "kind": "minecraft", "source": "Minecraft"}
MC_MODEL = {"id": "m", "kind": "mlx", "drive": "intent", "name": "M", "vision": True}


class OnCloseTests(unittest.TestCase):
    def test_on_close_cancel_keeps_app(self):
        app = _mini_app()
        p = mock.Mock()
        p.poll.return_value = None        # 任务正在运行
        app.proc = p
        with mock.patch.object(console_app.messagebox, "askyesno", return_value=False), \
             mock.patch.object(console_app.os, "killpg") as killpg:
            app.on_close()
        app.root.destroy.assert_not_called()
        killpg.assert_not_called()


class ServiceHealthTests(unittest.TestCase):
    def test_start_service_bg_flapping_health_no_crash(self):
        app = _mini_app()
        flapping = {"loaded": True}
        with mock.patch.object(console_app, "service_health", return_value=flapping) as sh, \
             mock.patch.object(app, "refresh_health") as rh, \
             mock.patch.object(console_app.threading, "Thread") as th:
            app.start_service_bg()
        sh.assert_called_once_with()
        rh.assert_called_once_with()
        th.assert_not_called()
        self.assertEqual(_drain(app.q), [])

    def test_start_service_bg_consumes_pending_when_loaded(self):
        app = _mini_app(_pending_play=(["py", "desktop_play.py"], "MC"))
        with mock.patch.object(console_app, "service_health", return_value={"loaded": True}), \
             mock.patch.object(app, "refresh_health") as rh:
            app.start_service_bg()
        self.assertEqual(_drain(app.q), [("pending", True)])
        rh.assert_not_called()

    def test_pending_no_lost_when_service_races(self):
        app = _mini_app(model=dict(MC_MODEL), selected_local=dict(MC_GAME))
        seq = iter([{"loaded": False}, {"loaded": True}])  # 探测抖动
        with mock.patch.object(console_app, "service_health", side_effect=lambda: next(seq)), \
             mock.patch.object(console_app.threading, "Thread") as th:
            app.start_play()
        self.assertIsNotNone(app._pending_play)
        th.assert_not_called()
        self.assertIn(("pending", True), _drain(app.q))
        # poll 消费入队项，最终触发后台运行
        app.q.put(("pending", True))
        with mock.patch.object(app, "_run_bg") as run_bg, \
             mock.patch.object(app, "_refresh_controls"), \
             mock.patch.object(console_app.messagebox, "showwarning"):
            app.poll()
        run_bg.assert_called_once()


class HealthDisplayTests(unittest.TestCase):
    def test_web_mode_blind_model_health_not_primary_warning(self):
        blind = {"id": "blind", "kind": "mlx", "drive": "none",
                 "name": "Text", "params": "7B", "ready": True}
        app = _mini_app(mode="web", model=blind, models=[blind])
        state = {"infer": None, "browser": True, "engine": True, "static": False,
                 "model_ok": False, "ollama": False, "model_id": "blind"}
        app._apply_health(state)
        self.assertEqual(app.health_title.config.call_args.kwargs.get("text"), "运行正常")
        self.assertEqual(app.health_dot.config.call_args.kwargs.get("fg"), console_app.GREEN)
        # 四项子状态里的推理模型仍如实显示纯文本
        self.assertEqual(app.checks[0][2].config.call_args.kwargs.get("text"), "不能看图")

    def test_probe_health_uses_model_snapshot_on_switch(self):
        mA = {"id": "A", "kind": "mlx", "drive": "intent", "name": "Vision"}
        mB = {"id": "B", "kind": "mlx", "drive": "none", "name": "Text"}
        app = _mini_app(model=mA, models=[mA, mB])
        with mock.patch.object(console_app.threading, "Thread") as th:
            console_app.App.refresh_health(app)       # 调真实方法捕获快照
        snapshot = th.call_args.kwargs["args"][0]
        self.assertIs(snapshot, mA)
        app.model = mB                                # 探测飞行中切模型
        with mock.patch.object(console_app, "service_health", return_value={"loaded": True}), \
             mock.patch.object(console_app, "ollama_tags", return_value=[]), \
             mock.patch.object(console_app, "port_open", return_value=True), \
             mock.patch.object(console_app, "static_ok", return_value=True):
            app._probe_health(snapshot)
        state = app.q.get_nowait()[1]
        self.assertEqual(state["model_id"], "A")
        self.assertTrue(state["model_ok"])
        app._apply_health(state)
        self.assertEqual(app.checks[0][2].config.call_args.kwargs.get("text"), "已加载")
        self.assertNotEqual(app.health_title.config.call_args.kwargs.get("text"),
                            "模型不可用 · 不能看图")


class OrphanCleanupTests(unittest.TestCase):
    def test_orphan_cleanup_skips_unrelated_pgid(self):
        with tempfile.TemporaryDirectory() as td:
            lock = Path(td) / ".command-pgid"
            lock.write_text(json.dumps({"pgid": 7777, "pid": 8888}))
            app = _mini_app()
            with mock.patch.object(console_app, "APP_DIR", Path(td)), \
                 mock.patch.object(console_app.os, "getpgid", return_value=7777), \
                 mock.patch.object(console_app.subprocess, "run",
                                   return_value=mock.Mock(stdout="/usr/bin/Notes --flag\n")), \
                 mock.patch.object(console_app.os, "killpg") as killpg:
                app._cleanup_orphans()
            killpg.assert_not_called()
            self.assertFalse(lock.exists())

    def test_orphan_cleanup_kills_owned_pgid(self):
        with tempfile.TemporaryDirectory() as td:
            lock = Path(td) / ".command-pgid"
            lock.write_text(json.dumps({"pgid": 7777, "pid": 8888}))
            app = _mini_app()
            cmdline = f"{console_app.PY} {console_app.DESKTOP_PLAY} --target minecraft:test\n"
            with mock.patch.object(console_app, "APP_DIR", Path(td)), \
                 mock.patch.object(console_app.os, "getpgid", return_value=7777), \
                 mock.patch.object(console_app.subprocess, "run",
                                   return_value=mock.Mock(stdout=cmdline)), \
                 mock.patch.object(console_app.os, "killpg") as killpg:
                app._cleanup_orphans()
            killpg.assert_any_call(7777, 0)
            killpg.assert_any_call(7777, signal.SIGTERM)

    def test_orphan_cleanup_legacy_int_still_kills(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / ".command-pgid").write_text("7777\n")
            app = _mini_app()
            with mock.patch.object(console_app, "APP_DIR", Path(td)), \
                 mock.patch.object(console_app.os, "killpg") as killpg:
                app._cleanup_orphans()
            killpg.assert_any_call(7777, signal.SIGTERM)


class LogLimitTests(unittest.TestCase):
    def test_term_insert_trims_old_lines(self):
        app = _mini_app()
        with mock.patch.object(console_app, "MAX_LOG_LINES", 2):
            app.term.index.return_value = "3.0"
            app.term.yview.return_value = (0.0, 1.0)
            app.term_insert("hello\n", "out")
        app.term.delete.assert_called_once_with("1.0", "2.0")
        states = [c.kwargs.get("state") for c in app.term.configure.call_args_list]
        self.assertEqual(states, ["normal", "disabled"])
        app.term.see.assert_called_once_with("end")


class MineflayerActionTests(unittest.TestCase):
    def test_no_action_sends_all_false_control(self):
        fake = FakeBridge()
        decisions = [
            {"action": {"keys_33ms": [["W"]]}, "sec": 0.1, "provider": "t"},
            {"action": None, "sec": 0.1, "provider": "t"},
        ]
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "steps.jsonl"
            with mock.patch.object(desktop_play.mc_controller, "available",
                                   return_value={"ok": True, "offscreenReady": False}), \
                 mock.patch.object(desktop_play.mc_controller, "start", return_value=fake), \
                 mock.patch.object(desktop_play.models, "decide", side_effect=decisions):
                rc = desktop_play.run_mineflayer(MC_GAME, MC_MODEL, _mc_args(),
                                                 Path(td), log, "go", "r1")
            self.assertEqual(rc, 0)
            rows = [json.loads(x) for x in log.read_text().splitlines()]
        self.assertEqual(fake.applied[0], {"keys_33ms": [["W"]]})
        self.assertEqual(fake.applied[1], {"keys_33ms": []})
        self.assertEqual(rows[1]["commands"],[])
        self.assertTrue(fake.stopped)


class BridgeErrorTests(unittest.TestCase):
    def test_request_raises_on_bridge_error(self):
        ctrl = object.__new__(mc_controller.Controller)
        ctrl._id = 0
        ctrl._buf = ""
        with mock.patch.object(ctrl, "_write"), \
             mock.patch.object(ctrl, "_read_line",
                               return_value={"type": "error", "message": "bot 已断开"}):
            with self.assertRaises(RuntimeError) as cm:
                ctrl._request({"type": "render"})
        self.assertIn("已断开", str(cm.exception))

    def test_run_mineflayer_fails_fast_on_disconnect(self):
        stdout = mock.Mock()
        stdout.fileno.return_value = 42
        proc = mock.Mock()
        proc.poll.return_value = None
        proc.stdout = stdout
        proc.stdin = mock.Mock()
        ctrl = mc_controller.Controller(proc)
        err_line = (json.dumps({"type": "error", "message": "Mineflayer bot 已断开"}) + "\n").encode()
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(desktop_play.mc_controller, "available",
                                   return_value={"ok": True, "offscreenReady": False}), \
                 mock.patch.object(desktop_play.mc_controller, "start", return_value=ctrl), \
                 mock.patch.object(desktop_play.models, "decide",
                                   side_effect=AssertionError("断线后不应继续推理")), \
                 mock.patch.object(mc_controller.select, "select",
                                   return_value=([stdout], [], [])), \
                 mock.patch.object(mc_controller.os, "read", return_value=err_line):
                rc = desktop_play.run_mineflayer(MC_GAME, MC_MODEL, _mc_args(steps=3),
                                                 Path(td), Path(td) / "steps.jsonl", "go", "r2")
        self.assertEqual(rc, 1)


class NonBlockingReadTests(unittest.TestCase):
    def _ctrl(self, stdout):
        ctrl = object.__new__(mc_controller.Controller)
        ctrl._buf = ""
        ctrl.proc = mock.Mock(stdout=stdout)
        return ctrl

    def test_write_sends_bytes(self):
        stdout = mock.Mock()
        stdout.fileno.return_value = 42
        ctrl = self._ctrl(stdout)
        ctrl.proc.poll.return_value = None   # proc 仍在运行
        ctrl._write({"type": "control", "state": {}})
        payload = ctrl.proc.stdin.write.call_args.args[0]
        self.assertIsInstance(payload, bytes)
        self.assertTrue(payload.endswith(b"\n"))
        self.assertEqual(json.loads(payload.decode("utf-8")), {"type": "control", "state": {}})
        ctrl.proc.stdin.flush.assert_called_once()

    def test_read_line_reassembles_half_lines(self):
        stdout = mock.Mock()
        stdout.fileno.return_value = 42
        ctrl = self._ctrl(stdout)
        chunks = [b'{"type": "rea', b'dy", "ok": true}\n']
        with mock.patch.object(mc_controller.select, "select",
                               return_value=([stdout], [], [])), \
             mock.patch.object(mc_controller.os, "read", side_effect=chunks):
            msg = ctrl._read_line(5)
        self.assertEqual(msg, {"type": "ready", "ok": True})
        self.assertEqual(ctrl._buf, "")

    def test_read_line_times_out_on_incomplete_line(self):
        stdout = mock.Mock()
        stdout.fileno.return_value = 42
        ctrl = self._ctrl(stdout)
        with mock.patch.object(mc_controller.select, "select",
                               return_value=([stdout], [], [])), \
             mock.patch.object(mc_controller.os, "read", return_value=b'{"partial": 1'):
            with self.assertRaises(TimeoutError):
                ctrl._read_line(0.05)

    def test_read_line_raises_on_eof(self):
        stdout = mock.Mock()
        stdout.fileno.return_value = 42
        ctrl = self._ctrl(stdout)
        with mock.patch.object(mc_controller.select, "select",
                               return_value=([stdout], [], [])), \
             mock.patch.object(mc_controller.os, "read", return_value=b""):
            with self.assertRaises(RuntimeError):
                ctrl._read_line(5)


class BridgeJsStaticTests(unittest.TestCase):
    def test_render_disabled_recovers_on_transient(self):
        src = (APP_DIR / "mc_bridge.js").read_text(encoding="utf-8")
        for token in ("renderFailures", "RENDER_MAX_FAILURES = 3", "服务未就绪",
                      "超时", "内容为空", "Chrome", "canvas",
                      "prismarine-viewer", "未找到",
                      "noteRenderFailure", "isEnvRenderFailure", "renderFailures = 0"):
            with self.subTest(token=token):
                self.assertIn(token, src)
        # render catch 中不再无条件永久禁用；bad-json 不再重复发 error
        self.assertNotRegex(src, r"warn\('render', e\);\s*renderDisabled = reason;")
        self.assertNotIn("message: 'bad JSON line'", src)


if __name__ == "__main__":
    unittest.main()
