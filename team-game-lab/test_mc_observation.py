"""离线检查 Mineflayer 观测、输入回执和后台驱动的结算边界。"""
import io
import json
import os
import runpy
import sys
import unittest
from contextlib import nullcontext, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from mc_controller import Controller


class ObservationTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "view.png"
        self.bot = Controller(SimpleNamespace(poll=lambda: 0))

    def test_missing_frame_and_missing_state_never_make_a_blank_map(self):
        failed = dict(ok=False, reason="没有渲染器")
        for render, state, error, message in (
                (TimeoutError("render"), TimeoutError("state"), TimeoutError, "state"),
                (failed, TimeoutError("state"), TimeoutError, "state"),
                (failed, RuntimeError("bot 已断开"), RuntimeError, "已断开"),
                (TimeoutError("render"), dict(ok=True,data={}), TimeoutError, "render"),
                (failed, dict(ok=True,data={}), RuntimeError, "缺少可用观测"),
                (failed, dict(ok=False,data=dict(health=20)), RuntimeError, "缺少可用观测"),
                (failed, dict(ok=True,data=[]), RuntimeError, "缺少可用观测"),
                (failed, dict(ok=True,data=dict(blocks=[])), RuntimeError, "缺少可用观测")):
            with self.subTest(render=render,state=state), \
                    patch.object(self.bot, "_request", side_effect=[render,state]) as request, \
                    self.assertRaisesRegex(error, message):
                self.bot.render_view(self.path)
            self.assertEqual([c.args[0]["type"] for c in request.call_args_list], ["render","state"])
            self.assertFalse(self.path.exists())

    def test_render_timeout_can_use_fresh_state_including_zero_health(self):
        state = dict(pos=dict(x=1,y=5,z=0), health=0, inventory=[])
        with patch.object(self.bot, "_request", side_effect=[TimeoutError("render"), dict(ok=True,data=state)]):
            view = self.bot.render_view(self.path)
        self.assertEqual((view["mode"],view["reason"],view["state"]["travel"]), ("schematic","render",0))
        self.assertTrue(self.path.read_bytes().startswith(b"\x89PNG"))

    def test_real_frame_tolerates_missing_metadata_but_not_disconnect(self):
        self.path.write_bytes(b"frame")
        with patch.object(self.bot,"_request",side_effect=[dict(ok=True),TimeoutError("state")]):
            view = self.bot.render_view(self.path)
        self.assertEqual((view["mode"],view["state"]), ("offscreen",{}))
        self.assertEqual(self.path.read_bytes(), b"frame")
        with patch.object(self.bot,"_request",side_effect=[dict(ok=True), RuntimeError("连接关闭")]), \
                self.assertRaisesRegex(RuntimeError, "连接关闭"):
            self.bot.render_view(self.path)

    def test_zero_byte_frame_is_not_an_observation(self):
        self.path.touch()
        with patch.object(self.bot, "_request", side_effect=[dict(ok=True), TimeoutError("state")]), \
                self.assertRaisesRegex(TimeoutError, "state"):
            self.bot.render_view(self.path)


class WorkerResultTests(unittest.TestCase):
    def worker(self, *, failure=None, wait=False):
        """运行真正的 team_mc 命令行入口，只替换游戏、模型和系统服务。"""
        bot = Controller(SimpleNamespace(poll=lambda: 0))
        bot.stop = Mock()
        self.calls = []
        def request(cmd, timeout):
            kind = cmd["type"]
            self.calls.append(kind)
            if failure == "observe" or (failure == "ack" and kind == "input"):
                raise TimeoutError(kind)
            if kind == "render":
                Path(cmd["path"]).write_bytes(b"frame")
                return dict(ok=True)
            if kind == "state":
                return dict(ok=True,data=dict(pos=dict(x=0,y=64,z=0), yaw=0, inventory=[]))
            if kind == "input":
                if failure == "disconnect":
                    raise RuntimeError("bot 已断开")
                return dict(type="inputResult",idle=True,applied=[])
            raise AssertionError(kind)
        bot._request = request
        output = io.StringIO()
        script = str(Path(__file__).with_name("team_mc.py"))
        role = dict(task="wait",text="等待观察") if wait else dict(task="play",text="自由操作")
        action = dict(keys_33ms=[["w"]]) if failure else {}
        with TemporaryDirectory() as folder, patch.dict(os.environ, HOME=folder, AUTOPLAY_GAME_HISTORY="{}"), \
                patch.object(sys, "argv", [script,"--roles","1","--steps","1","--port","12345"]), \
                patch("signal.signal"), patch("team_runtime.session", return_value=nullcontext({})), \
                patch("team_runtime.check_memory"), patch("mc_controller.start",return_value=bot), \
                patch("mc_guide.guide_snapshot", return_value=None), patch("team_vision.log"), \
                patch("team_vision.review_sample"), patch("team_vision.assignments",return_value=dict(A=role)), \
                patch("team_vision.predict",return_value=dict(action=action)) as predict, redirect_stdout(output):
            if failure == "infer":
                predict.side_effect = TimeoutError("infer")
            try:
                runpy.run_path(script, run_name="__main__")
            except SystemExit as exc:
                code = exc.code
            else:
                code = 0
        bot.stop.assert_called_once()
        self.predictions = predict.call_count
        return code, output.getvalue().strip()

    def test_timeout_aborts_without_counting_a_round_or_replaying_input(self):
        for failure, calls in (("observe", ["render","state"]), ("infer", ["render","state"]),
                               ("ack", ["render","state","input"])):
            with self.subTest(failure=failure):
                code, output = self.worker(failure=failure)
                self.assertEqual(code, 1)
                self.assertTrue(output.startswith("[error] TimeoutError: "), output)
                self.assertNotIn("WEB_RESULT", output)
                self.assertEqual(self.calls, calls)
                self.assertEqual(self.predictions, int(failure != "observe"))

    def test_disconnect_is_fatal_and_not_a_timeout(self):
        code, output = self.worker(failure="disconnect")
        self.assertEqual((code,output), (1,"[error] bot 已断开"))
        self.assertEqual(self.calls.count("input"), 1)

    def test_wait_and_acknowledged_idle_are_valid_zero_input_rounds(self):
        for wait in (True,False):
            with self.subTest(wait=wait):
                code, output = self.worker(wait=wait)
                self.assertEqual(code, 0)
                self.assertTrue(output.startswith("WEB_RESULT "),output)
                result = json.loads(output.split(" ",1)[1])
                self.assertEqual((result["inputs"], result["perRole"]), (0,{"A":0}))
                self.assertEqual(self.calls.count("input"), int(not wait))
                self.assertEqual(self.predictions, int(not wait))
