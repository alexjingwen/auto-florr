#!/usr/bin/env python3
"""零占用链路单测：不启动游戏、不发真实键鼠、不截屏、不连 MC 服务器。"""
import argparse
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

import desktop_play  # noqa: E402
import mc_controller  # noqa: E402


class FakeBridge:
    def __init__(self):
        self.applied = []
        self.stopped = False
        self.rendered = []

    def render_view(self, path):
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"\x89PNG\r\n\x1a\n")
        self.rendered.append(str(p))
        return {"mode": "schematic", "path": str(p), "reason": "test fallback"}

    def apply(self, action):
        self.applied.append(action)
        return [{"type":"inputResult"}] if any(action.get("keys_33ms",[])) else []

    def stop(self):
        self.stopped = True


class WindowCaptureTests(unittest.TestCase):
    def test_capture_window_uses_window_id_and_aspect_preserving_resize(self):
        with mock.patch.object(desktop_play.subprocess, "run") as run:
            desktop_play.capture_window(4321, "/tmp/no-input-frame.png")
        args = run.call_args_list[0].args[0]
        self.assertEqual(args, ["screencapture", "-x", "-l", "4321", "/tmp/no-input-frame.png"])
        self.assertEqual(run.call_args_list[1].args[0],
                         ["sips", "-Z", "1280", "/tmp/no-input-frame.png",
                          "--out", "/tmp/no-input-frame.png"])

    def test_capture_window_no_id_never_falls_back_by_default(self):
        with mock.patch.object(desktop_play, "capture", return_value="fallback") as cap:
            with mock.patch.object(desktop_play.subprocess, "run") as run:
                self.assertIsNone(desktop_play.capture_window(None, "/tmp/x.png"))
        cap.assert_not_called()
        run.assert_not_called()

    def test_capture_window_error_never_falls_back_by_default(self):
        err = subprocess.CalledProcessError(1, "screencapture")
        with mock.patch.object(desktop_play.subprocess, "run", side_effect=err) as run:
            with mock.patch.object(desktop_play, "capture", return_value="fallback") as cap:
                self.assertIsNone(desktop_play.capture_window(99, "/tmp/x.png"))
        cap.assert_not_called()
        run.assert_called_once()

    def test_capture_window_explicit_fallback_only(self):
        with mock.patch.object(desktop_play, "capture", return_value="fallback") as cap:
            with mock.patch.object(desktop_play.subprocess, "run", side_effect=OSError("boom")):
                self.assertEqual(
                    desktop_play.capture_window(99, "/tmp/x.png", allow_fallback=True), "fallback")
        cap.assert_called_once_with("/tmp/x.png")

    def test_image_size_parses_sips_output(self):
        out = "/tmp/x.png\n  pixelWidth: 1234\n  pixelHeight: 567\n"
        with mock.patch.object(desktop_play.subprocess, "run",
                               return_value=mock.Mock(stdout=out)) as run:
            self.assertEqual(desktop_play.image_size("/tmp/x.png"), (1234, 567))
        self.assertEqual(run.call_args.args[0],
                         ["sips", "-g", "pixelWidth", "-g", "pixelHeight", "/tmp/x.png"])

    def test_image_size_falls_back_on_bad_output(self):
        with mock.patch.object(desktop_play.subprocess, "run",
                               return_value=mock.Mock(stdout="garbage")):
            self.assertEqual(desktop_play.image_size("/tmp/x.png"), (1280, 720))

    def test_list_windows_degrades_without_frameworks(self):
        with mock.patch.object(desktop_play, "_frameworks", return_value=(None, None)):
            self.assertEqual(desktop_play.list_windows(), [])

    def test_find_window_id_minecraft(self):
        wins = [
            {"id": 7, "pid": 1, "owner": "Finder", "name": "Desktop", "layer": 0, "bounds": {}},
            {"id": 91, "pid": 2, "owner": "java", "name": "Minecraft 26.4", "layer": 0,
             "bounds": {"Width": 800, "Height": 600}},
            {"id": 92, "pid": 2, "owner": "java", "name": "Minecraft overlay", "layer": 3,
             "bounds": {"Width": 10, "Height": 10}},
        ]
        with mock.patch.object(desktop_play, "list_windows", return_value=wins):
            self.assertEqual(desktop_play.find_window_id({"kind": "minecraft", "name": "Minecraft 26.4"}), 91)

    def test_find_window_id_by_game_name(self):
        wins = [
            {"id": 11, "pid": 3, "owner": "Other", "name": "Notes", "layer": 0, "bounds": {}},
            {"id": 12, "pid": 4, "owner": "Game Center", "name": "NTE Client", "layer": 0,
             "bounds": {"Width": 640, "Height": 480}},
        ]
        with mock.patch.object(desktop_play, "list_windows", return_value=wins):
            self.assertEqual(desktop_play.find_window_id({"kind": "app", "name": "NTE"}), 12)
            self.assertIsNone(desktop_play.find_window_id({"kind": "app", "name": "Absent"}))

    def test_find_window_id_none_on_no_layer0(self):
        wins = [{"id": 1, "owner": "java", "name": "Minecraft", "layer": 8, "bounds": {}}]
        with mock.patch.object(desktop_play, "list_windows", return_value=wins):
            self.assertIsNone(desktop_play.find_window_id({"kind": "minecraft"}))


class DependencyTests(unittest.TestCase):
    def test_available_hint_when_deps_missing(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(mc_controller, "BRIDGE_DIR", Path(td) / "missing"):
                with mock.patch.object(mc_controller.shutil, "which", return_value=None):
                    with mock.patch.object(mc_controller, "NODE_CANDIDATES", ()):
                        res = mc_controller.available()
        self.assertFalse(res["ok"])
        self.assertIn("npm install mineflayer", res["hint"])
        self.assertFalse(res["offscreenReady"])
        self.assertEqual(res["viewMode"], "schematic")

    def test_available_reports_schematic_when_offscreen_missing(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            (base / "node_modules" / "mineflayer").mkdir(parents=True)
            with mock.patch.object(mc_controller, "BRIDGE_DIR", base), \
                 mock.patch.object(mc_controller, "_node_path", return_value="/bin/node"), \
                 mock.patch.object(mc_controller, "CHROME", base / "absent-chrome"):
                res = mc_controller.available()
        self.assertTrue(res["ok"])
        self.assertFalse(res["offscreenReady"])
        self.assertEqual(res["viewMode"], "schematic")
        self.assertIn("状态示意图模式只需 mineflayer", res["hint"])
        self.assertIn("npm install prismarine-viewer canvas", res["offscreenHint"])

    def test_available_reports_offscreen_when_all_deps_present(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            (base / "node_modules" / "mineflayer").mkdir(parents=True)
            (base / "node_modules" / "prismarine-viewer").mkdir(parents=True)
            canvas = base / "node_modules" / "canvas" / "build" / "Release" / "canvas.node"
            canvas.parent.mkdir(parents=True)
            canvas.write_bytes(b"x")
            chrome = base / "Google Chrome"
            chrome.write_bytes(b"x")
            with mock.patch.object(mc_controller, "BRIDGE_DIR", base), \
                 mock.patch.object(mc_controller, "_node_path", return_value="/bin/node"), \
                 mock.patch.object(mc_controller, "CHROME", chrome):
                res = mc_controller.available()
        self.assertTrue(res["ok"])
        self.assertTrue(res["offscreenReady"])
        self.assertEqual(res["viewMode"], "offscreen")
        self.assertIsNone(res["hint"])


class ExecuteScaleTests(unittest.TestCase):
    target = (77, 123, 0, 0, 1920, 1080)

    def test_execute_uses_separate_axis_scales(self):
        action = {"mouse": {"dx": 10, "dy": 20}, "keys_33ms": []}
        with mock.patch.object(desktop_play, "_front_target", return_value=self.target), \
             mock.patch.object(desktop_play.subprocess, "run") as run:
            run.return_value.returncode = 0
            cursor, calls, _ = desktop_play.execute(
                action, [100, 100], (2.0, 0.5), [1920, 1080], target=self.target)
        self.assertEqual(cursor, [120, 110])
        self.assertEqual(calls, [{"tool": "mouse_move", "to": [120, 110]}])
        run.assert_called_once_with(["cliclick", "m:120,110"], capture_output=True, text=True)

    def test_execute_letter_and_special_keys(self):
        """字母/数字键走 cliclick t:，特殊键走 kp:；kp: 不接受普通字符。"""
        action = {"mouse": {}, "keys_33ms": [["W", "Space"]]}
        with mock.patch.object(desktop_play, "_front_target", return_value=self.target), \
             mock.patch.object(desktop_play.subprocess, "run") as run:
            run.return_value.returncode = 0
            _, _, pressed = desktop_play.execute(
                action, [100, 100], (1.0, 1.0), [1920, 1080], target=self.target)
        self.assertEqual(pressed, ["W", "Space"])
        self.assertEqual([c.args[0] for c in run.call_args_list],
                         [["cliclick", "t:w"], ["cliclick", "kp:space"]])

    def test_execute_dry_run_does_not_move_mouse(self):
        action = {"mouse": {"dx": 10, "dy": 20}, "keys_33ms": [["W"]]}
        with mock.patch.object(desktop_play.subprocess, "run") as run:
            cursor, calls, pressed = desktop_play.execute(
                action, [100, 100], (2.0, 0.5), [1920, 1080], dry=True)
        self.assertEqual(cursor, [120, 110])
        # dry 只记录意图，不真正调用 cliclick
        self.assertEqual(pressed, ["W"])
        self.assertEqual(calls, [{"tool": "key", "key": "W"}])
        run.assert_not_called()

    def test_window_coordinates_and_focus_checked_before_each_input(self):
        windows = [dict(id=77, pid=123, layer=0, bounds=dict(X=-700, Y=50, Width=600, Height=450))]
        action = {"mouse": {"dx": 999, "dy": -999}, "keys_33ms": [["RB", "W"]]}
        with mock.patch.object(desktop_play, "list_windows", side_effect=[windows, windows, windows, []]), \
             mock.patch.object(desktop_play, "_run_cliclick", return_value=True) as send:
            target = desktop_play._front_target(77)
            _, calls, pressed = desktop_play.execute(
                action, [300, 225], (1, 1), (600, 450), target=target)
        self.assertEqual(send.call_args_list, [mock.call(["m:=-101,51"]), mock.call(["rc:=-101,51"])])
        self.assertEqual(len(calls), 2)
        self.assertEqual(pressed, [])


class RunInputFallbackTests(unittest.TestCase):
    def test_launch_finds_window_after_wait_and_discards_action_on_focus_loss(self):
        game = dict(id="app:test", name="Test Game", source="app")
        args = argparse.Namespace(dry_run=False, allow_control=True, launch=True, wait=0,
                                  steps=1, allow_fullscreen_fallback=False)
        window = dict(id=77, pid=123, layer=0, owner="Test Game", bounds=dict(X=50, Y=50, Width=600, Height=450))
        windows = []

        def decide(*args, **kwargs):
            windows.insert(0, dict(window, id=88, pid=234))
            return {"action": {"mouse": {"dx": 10, "dy": 0}, "keys_33ms": [["W"]]}}

        with tempfile.TemporaryDirectory() as td, \
             mock.patch.object(desktop_play.localgames, "launch", return_value=True), \
             mock.patch.object(desktop_play.time, "sleep", side_effect=lambda _: windows.append(window)), \
             mock.patch.object(desktop_play, "list_windows", return_value=windows), \
             mock.patch.object(desktop_play, "capture_window", return_value="test.png") as capture, \
             mock.patch.object(desktop_play, "image_size", return_value=(600, 450)), \
             mock.patch.object(desktop_play, "AdaptiveLoop"), \
             mock.patch.object(desktop_play.models, "decide", side_effect=decide) as model, \
             mock.patch.object(desktop_play, "_run_cliclick") as send:
            out = Path(td)
            desktop_play.run_input(game, dict(id="m", name="Model"), args, None, out,
                                   out / "steps.jsonl", "go", "t1")
        self.assertEqual(capture.call_args.args[0], 77)
        model.assert_called_once()
        send.assert_not_called()

    def test_no_window_no_flag_skips_step_without_capture(self):
        game = {"id": "app:test", "name": "Test Game", "source": "app"}
        model = {"id": "m", "name": "Model"}
        args = argparse.Namespace(dry_run=True, allow_control=False, launch=False, wait=0,
                                  steps=2, allow_fullscreen_fallback=False)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            log = out / "steps.jsonl"
            with mock.patch.object(desktop_play, "find_window_id", return_value=None), \
                 mock.patch.object(desktop_play, "screen_size", return_value=(1920, 1080)), \
                 mock.patch.object(desktop_play, "capture",
                                   side_effect=AssertionError("不得全屏截图")), \
                 mock.patch.object(desktop_play.models, "decide",
                                   side_effect=AssertionError("无帧不得推理")):
                rc = desktop_play.run_input(game, model, args, None, out, log, "go", "t1")
            # 一步都没抓到画面（未开游戏窗口）应以退出码 2 收尾，不能再误报成功（退出码 0）
            self.assertEqual(rc, 2)
            rows = [json.loads(x) for x in log.read_text().splitlines()]
            self.assertEqual(len(rows), 2)
            self.assertTrue(all(r["error"] == "frameError" for r in rows))
            self.assertEqual(list(out.glob("frame-*.png")), [])


class SchematicFallbackTests(unittest.TestCase):
    def test_render_failure_uses_state_schematic_without_screen(self):
        state = {"pos": {"x": 1.0, "y": 64.0, "z": -2.0}, "health": 13, "food": 17,
                 "blocks": [{"x": 1, "y": 0, "z": 0, "name": "grass_block"}],
                 "entities": [{"name": "Zombie", "x": 2, "y": 0, "z": 1}]}
        answers = [
            {"type": "renderResult", "id": 1, "ok": False, "reason": "no headless renderer"},
            {"type": "stateResult", "id": 2, "ok": True, "data": state},
        ]
        ctrl = object.__new__(mc_controller.Controller)
        ctrl._id = 0
        ctrl._stderr_file = None
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "frame.png"
            with mock.patch.object(mc_controller.Controller, "_request", side_effect=answers):
                with mock.patch.object(mc_controller.subprocess, "run",
                                       side_effect=AssertionError("不得截屏")):
                    view = ctrl.render_view(out)
            self.assertEqual(view["mode"], "schematic")
            self.assertEqual(view["reason"], "no headless renderer")
            png = out.read_bytes()
            self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(tuple(int.from_bytes(png[16 + i:20 + i], "big") for i in (0, 4)),
                             (1280, 720))
            self.assertGreater(len(png), 2000)


class MineflayerModeTests(unittest.TestCase):
    def test_no_screen_no_cliclick_no_execute(self):
        fake = FakeBridge()
        games = [{"id": "minecraft:test", "name": "Minecraft Test",
                  "source": "Minecraft", "kind": "minecraft"}]
        model = {"kind": "mlx", "id": "test-model", "name": "Test Model", "vision": True}
        decision = {"action": {"thought": "move", "mouse": {"dx": 3, "dy": 0, "wheel": 0},
                               "keys_33ms": [["W"]]},
                    "sec": 0.1, "provider": "test"}
        with tempfile.TemporaryDirectory() as td:
            argv = ["desktop_play.py", "--target", "minecraft:test", "--controller", "mineflayer",
                    "--steps", "1", "--run-id", "no-input-test", "--allow-control", "--launch"]
            with mock.patch.object(sys, "argv", argv), \
                 mock.patch.object(desktop_play.localgames, "scan", return_value=games), \
                 mock.patch.object(desktop_play.models, "current", return_value=model), \
                 mock.patch.object(desktop_play.models, "decide", return_value=decision), \
                 mock.patch.object(desktop_play.mc_controller, "available",
                                   return_value={"ok": True}), \
                 mock.patch.object(desktop_play.mc_controller, "start", return_value=fake), \
                 mock.patch.object(desktop_play, "RUNS", Path(td)), \
                 mock.patch.object(desktop_play, "execute",
                                   side_effect=AssertionError("不得调用 execute")), \
                 mock.patch.object(desktop_play, "capture",
                                   side_effect=AssertionError("不得截屏")), \
                 mock.patch.object(desktop_play, "capture_window",
                                   side_effect=AssertionError("不得抓窗口")), \
                 mock.patch.object(desktop_play.subprocess, "run") as run:
                rc = desktop_play.main()
            self.assertEqual(rc, 0)
            self.assertTrue(fake.stopped)
            self.assertEqual(len(fake.applied), 1)
            run.assert_not_called()
            rows = [json.loads(x) for x in (Path(td) / "no-input-test" / "steps.jsonl").read_text().splitlines()]
            self.assertEqual(rows[0]["controller"], "mineflayer")
            self.assertIsNone(rows[0]["windowId"])
            self.assertEqual(rows[0]["viewMode"], "schematic")
            self.assertEqual(rows[0]["commands"][0]["type"], "inputResult")

    def test_missing_dependency_exits_before_any_game_start(self):
        games = [{"id": "minecraft:test", "name": "Minecraft Test",
                  "source": "Minecraft", "kind": "minecraft"}]
        model = {"kind": "mlx", "id": "test-model", "name": "Test Model"}
        argv = ["desktop_play.py", "--target", "minecraft:test", "--controller", "mineflayer"]
        with mock.patch.object(sys, "argv", argv), \
             mock.patch.object(desktop_play.localgames, "scan", return_value=games), \
             mock.patch.object(desktop_play.models, "current", return_value=model), \
             mock.patch.object(desktop_play.mc_controller, "available",
                               return_value={"ok": False, "hint": "npm install mineflayer"}), \
             mock.patch.object(desktop_play.mc_controller, "start",
                               side_effect=AssertionError("依赖缺失不得启动 bridge")), \
             mock.patch.object(desktop_play.localgames, "launch",
                               side_effect=AssertionError("不得启动游戏")), \
             mock.patch.object(desktop_play.subprocess, "run") as run:
            self.assertEqual(desktop_play.main(), 2)
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
