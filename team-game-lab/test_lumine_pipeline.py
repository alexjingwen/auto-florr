"""Run the actual AutoPlay client against a local /act stub. No weights, keyboard or game."""
import contextlib
import io
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import console_app
import desktop_play as play
import mc_guide
import models
import webui_server as web

RAW = "<|action_start|>0 0 0" + "<|action_sep|> W" * 6 + "<|action_end|>"
MODEL = {"id": "mlx:lumine2", "name": "Lumine2", "kind": "mlx", "ready": True}


class ActStub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(data)
        n = len(data["frames"])
        if n != len(data["history"]) + 1 or n > self.server.capacity:
            code, reply = 500, {"error": "history/frames mismatch"}
        else:
            code = 200
            reply = {"raw": RAW, "action": {"keys_33ms": [["W"]] * 6}}
        body = json.dumps(reply).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class PipelineTests(unittest.TestCase):
    def setUp(self):
        server = self.server = HTTPServer(("127.0.0.1", 0), ActStub)
        server.requests, server.capacity = [], 4
        worker = threading.Thread(target=server.serve_forever, args=(.01,), daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        patch = mock.patch.object(models, "ACT", f"http://127.0.0.1:{server.server_port}/act")
        patch.start()
        self.addCleanup(patch.stop)

    def run_bot(self, steps=2, frames=1, policy="model", views=None, dry=False):
        stream = io.StringIO()
        bridge = self.bridge = mock.Mock(_travel=0.0, _escape_count=0)
        modes = iter(views or ["offscreen"] * steps)
        bridge.render_view.side_effect = lambda p: {"mode": next(modes), "path": str(p)}
        bridge.apply_model.return_value = [{"type": "model", "result": {"ok": True}}]
        bridge.pause.return_value = [{"type": "pause"}]
        args = SimpleNamespace(mc_host="127.0.0.1", mc_port=0, mc_username="mock", steps=steps,
                               mc_policy=policy, mc_mlx_frames=frames, dry_run=dry, mc_max_age_ms=10000)
        with tempfile.TemporaryDirectory() as td, contextlib.redirect_stdout(stream), \
                mock.patch("adaptive_loop.Planner", side_effect=AssertionError("显式策略不能调用图像规划")), \
                mock.patch.object(play.mc_controller, "available", return_value={"ok": True}), \
                mock.patch.object(play.mc_controller, "start", return_value=bridge):
            log = Path(td) / "steps.jsonl"
            rc = play.run_mineflayer({"name": "MC"}, MODEL, args, Path(td), log,
                                      mc_guide.MC_AUTO_INSTRUCTION, "test")
            self.rows = [json.loads(line) for line in log.read_text().splitlines()]
        bridge.stop.assert_called_once()
        self.summary = json.loads(stream.getvalue().split("SUMMARY ")[1].splitlines()[0])
        return rc

    def counts(self):
        return [(len(req["frames"]), len(req["history"])) for req in self.server.requests]

    def test_default_legacy_feedback_and_paired_history(self):
        stream = io.StringIO()
        bridge = mock.Mock(_travel=0.0, _escape_count=0, last_input={"ignored": []})
        def render(path):
            path.write_bytes(path.name.encode())
            return {"mode": "offscreen", "path": str(path),
                    "state": {"inventory": {"oak_log": 1}, "cursor": "oak_log"}}
        bridge.render_view.side_effect = render
        bridge.apply.return_value = [{"type": "inputResult", "applied": ["forward"]}]
        args = SimpleNamespace(mc_host="127.0.0.1", mc_port=0, mc_username="mock", steps=2)
        planner = mock.Mock(enabled=True, snapshot=(1, "当前目标：采集木材"))
        with tempfile.TemporaryDirectory() as td, contextlib.redirect_stdout(stream), \
                mock.patch("adaptive_loop.Planner", return_value=planner), \
                mock.patch.object(play.mc_controller, "available", return_value={"ok": True}), \
                mock.patch.object(play.mc_controller, "start", return_value=bridge):
            rc = play.run_mineflayer({"name": "MC", "id": "mc"}, MODEL, args, Path(td),
                                      Path(td) / "steps.jsonl", "go", "test")
        self.assertEqual(rc, 0, stream.getvalue())
        self.assertEqual(self.counts(), [(1, 0), (2, 1)])
        self.assertEqual(self.server.requests[-1]["history"], [RAW])
        self.assertEqual(self.server.requests[-1]["mode"], "Instant")
        self.assertEqual(self.server.requests[-1]["temperature"], 1.0)
        feedback = json.loads(planner.update.call_args.args[1])
        self.assertEqual(feedback["inventory"], [["oak_log", 1]])
        self.assertEqual(feedback["recent"][-1]["effect"], [["forward"]])
        self.assertEqual(bridge.apply.call_count, 2)
        bridge.apply_model.assert_not_called()
        self.assertEqual(stream.getvalue().count("SUMMARY "), 1)
        summary = json.loads(stream.getvalue().split("SUMMARY ")[1].splitlines()[0])
        self.assertEqual((summary["policy"], summary["modelSteps"]), ("legacy", 2))

    def test_20_single_frames_never_send_accumulated_history(self):
        self.assertEqual(self.run_bot(steps=20), 0)
        self.assertEqual(self.counts(), [(1, 0)] * 20)
        self.assertEqual(self.summary["actualModels"], ["mlx:lumine2"])
        self.assertTrue(all(r["mode"] == "Instant" and "示意图" not in r["instruction"]
                            for r in self.server.requests))

    def test_sliding_pairs_and_view_reset(self):
        views = ["offscreen"] * 4 + ["voxel"] * 2
        self.assertEqual(self.run_bot(6, 3, views=views), 0)
        self.assertEqual(self.counts(), [(1,0), (2,1), (3,2), (3,2), (1,0), (2,1)])
        req = self.server.requests[3]
        self.assertEqual(req["history"], [RAW, RAW])
        self.assertEqual([Path(f).name for f in req["frames"]],
                         ["frame-01.png", "frame-02.png", "frame-03.png"])
        self.assertIn("体素", self.server.requests[-1]["instruction"])
        self.bridge.apply.assert_not_called()

    def test_legacy_mismatch_resets_once_without_fallback(self):
        self.server.capacity = 1
        self.assertEqual(self.run_bot(4, 3), 0)
        self.assertEqual(self.counts(), [(1,0), (2,1), (1,0), (1,0), (1,0)])
        self.assertTrue(self.rows[1]["historyReset"])
        self.assertEqual(self.rows[1]["attempts"], 2)

    def test_protocol_error_fails_without_blind_retry(self):
        self.server.capacity = 0
        self.assertEqual(self.run_bot(), 1)
        self.assertEqual(len(self.server.requests), 1)
        self.assertIn("history/frames mismatch", self.summary["error"])
        self.assertEqual(self.summary["steps"], 1)
        self.bridge.apply.assert_not_called()

    def test_dry_run_is_observation_only_even_with_direct_policy(self):
        self.assertEqual(self.run_bot(dry=True), 0)
        for fn in (self.bridge.apply, self.bridge.apply_model, self.bridge.pause):
            fn.assert_not_called()
        self.assertEqual(self.summary["commandsSent"], 0)
        self.assertTrue(self.summary["dryRun"])

    def test_schematic_cannot_control(self):
        self.assertEqual(self.run_bot(1, views=["schematic"]), 1)
        self.bridge.pause.assert_called_once()
        self.assertFalse(self.server.requests)
        self.bridge.apply_model.assert_not_called()

    def test_stale_and_idle_actions_pause(self):
        bridge = mock.Mock()
        for action, age, expected in [({"keys_33ms": [["W"]]}, 1200, "stale"),
                                       ({"keys_33ms": [[]] * 6}, 10, "idle")]:
            self.assertEqual(play._mc_dispatch(bridge, "model", action, age, 1000)[1], expected)
        self.assertEqual(bridge.pause.call_count, 2)
        bridge.apply_model.assert_not_called()
        bridge.apply.assert_not_called()

    def test_failed_request_does_not_switch_models(self):
        with mock.patch.object(models, "decide", side_effect=[
                OSError("down"), {"provider": "mlx"}]) as decide, \
                mock.patch.object(models, "get") as get:
            with self.assertRaisesRegex(OSError, "down"):
                play.decide_with_retry(MODEL, ["a", "b"], "go", [RAW], attempts=1)
            b = play.decide_with_retry(MODEL, ["c"], "go", [], attempts=1)
        get.assert_not_called()
        self.assertEqual(decide.call_args_list[1].args, (MODEL, ["c"], "go", []))
        self.assertEqual(b["actualModel"], MODEL["id"])

    def test_mlx_one_frame_drops_unpaired_history(self):
        models.decide_mlx(["one"], "go", ["old"])
        self.assertEqual(self.counts(), [(1,0)])
        with self.assertRaises(models.MlxProtocolError):
            models.decide_mlx(["one", "two"], "go", [])

    def test_mlx_missing_shards_and_legacy_launch(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            directory = root / "lumine2"
            directory.mkdir()
            (directory / "config.json").write_text("{}")
            with mock.patch.object(models, "LUMINE2", directory), \
                    mock.patch.object(console_app, "ROOT", root):
                self.assertFalse(models.mlx_models()[0]["ready"])
                with self.assertRaises(FileNotFoundError):
                    console_app.mlx_service_cmd(models.mlx_models()[0])
                self.assertTrue(console_app.mlx_service_cmd(MODEL)[1].endswith("lumine_mlx.py"))
                (directory / "workflow.py").touch()
                self.assertIn("serve", console_app.mlx_service_cmd(MODEL))


class WebTests(unittest.TestCase):
    def setUp(self):
        with mock.patch.object(console_app, "run_json", return_value=None), \
                mock.patch.object(web.threading, "Thread"), \
                mock.patch.object(web.Backend, "_load_mc_stats"):
            self.ui = web.Backend()
        self.ui.model = dict(MODEL, drive="native")
        self.ui._run_bg = mock.Mock()

    def test_control_policy_and_frames_reach_cli(self):
        with mock.patch.object(console_app, "run_json", return_value={"ok": True, "status": {}}), \
                mock.patch.object(console_app, "service_health", return_value={"loaded": True}):
            response = self.ui.start_play({"mode": "mc", "mcPolicy": "model", "mcMlxFrames": 4})
        self.assertTrue(response["ok"])
        self.assertFalse(self.ui.auto_loop)
        cmd = self.ui._run_bg.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--mc-policy")+1], "model")
        self.assertEqual(cmd[cmd.index("--mc-mlx-frames")+1], "4")
        self.assertNotIn("--allow-control", cmd)

    def test_stop_while_server_starts_cancels_bot(self):
        def startup(script, cmd, *args, **kwargs):
            if cmd == "start":
                self.assertTrue(self.ui.stop_command()["ok"])
            return {"ok": True}
        with mock.patch.object(console_app, "run_json", side_effect=startup):
            response = self.ui.start_play({"mode": "mc", "mcPolicy": "model"})
        self.assertFalse(response["ok"])
        self.assertFalse(self.ui.mc_loop)
        self.ui._run_bg.assert_not_called()

    def test_stale_worker_cannot_start_after_stop(self):
        self.ui._pending_play = (["python"], "MC", "mc", 0)
        self.assertTrue(self.ui.stop_command()["ok"])
        self.assertIsNone(self.ui._pending_play)
        with mock.patch.object(web.subprocess, "Popen") as launch:
            self.ui._worker(["python"], ".", 0)
            launch.assert_not_called()

    def test_policy_must_be_known(self):
        for params in ({"mcPolicy": "other"}, {"mcMlxFrames": 5}, {"mcMlxFrames": True}):
            self.assertFalse(self.ui.start_play(dict(mode="mc", **params))["ok"])
            self.assertFalse(self.ui.mc_loop)
        self.ui._run_bg.assert_not_called()


if __name__ == "__main__":
    unittest.main()
