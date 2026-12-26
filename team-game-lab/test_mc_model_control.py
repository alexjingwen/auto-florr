"""模拟 bridge，覆盖独占直控、请求回执与空地图。"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import mc_controller


class ModelControlTests(unittest.TestCase):
    def setUp(self):
        self.ctrl = mc_controller.Controller(mock.Mock())
        self.ctrl._request = mock.Mock(return_value={"ok": True, "issues": ["MB"]})

    def test_direct_preserves_slices_and_feedback(self):
        action = {"keys_33ms": [["W", "Space"], [], ["RB", "MB"], ["LB"], [], ["A"]],
                  "mouse": {"dx": -2, "dy": 31, "wheel": 1}}
        result, = self.ctrl.apply_model(action)
        self.assertEqual(result["type"], "model")
        self.assertEqual(result["keys"], [["w", "space"], [], ["rb", "mb"], ["lb"], [], ["a"]])
        self.assertEqual(result["result"]["issues"], ["MB"])
        self.assertEqual(self.ctrl._request.call_count, 1)

    def test_snapshot_is_read_only_and_view_reuses_state(self):
        state = {"blocks": [{"name": "oak_log"}], "inventory": {"oak_log": 2},
                 "alive": True, "pos": {"x": 1, "z": 2}}
        response = {"ok": True, "data": state}
        self.ctrl._request.side_effect = [response, {"ok": True, "mode": "voxel"}, response]
        self.assertEqual(self.ctrl.snapshot()["inventory"], {"oak_log": 2})
        self.assertEqual(self.ctrl._travel, 0)
        self.assertNotIn("travel", state)
        self.assertIsNone(self.ctrl._last_pos)
        self.ctrl._request.assert_called_once_with({"type": "state", "readOnly": True}, timeout=12)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "frame.png"
            path.touch()
            view = self.ctrl.render_view(path)
        self.assertIs(view["state"], state)
        self.assertEqual(self.ctrl._last_pos, (1, 2))
        self.assertEqual(self.ctrl._request.call_count, 3)

    def test_plain_input_and_controlled_actions_are_separate(self):
        ack = {"type": "inputResult", "idle": False, "applied": [{"i": 0, "held": ["forward"]}],
               "ignored": ["mb"]}
        self.ctrl._request.side_effect = [ack, {"ok": True}, {"ok": True}]
        action = {"keys_33ms": [["W"], [], ["MB"]], "mouse": {"dy": 4}}
        self.assertEqual(self.ctrl.apply(action), [ack])
        self.assertEqual(self.ctrl.last_input, ack)
        self.ctrl.apply_model({"keys_33ms": [["W"]]}, collect={"item": "oak_log", "target": 3})
        self.ctrl.pause()
        sent = [call.args[0] for call in self.ctrl._request.call_args_list]
        self.assertEqual(sent[0], {"type": "input", "action": action})
        self.assertEqual(sent[1]["type"], "model")
        self.assertEqual(sent[2], {"type": "pause"})

    def test_collect_rejects_slots_clicks_and_bad_targets(self):
        goal = {"item": "oak_log", "target": 3}
        for action in ({"keys_33ms": [["RB"]]}, {"keys_33ms": [["W", "LB"]] * 6},
                       {"keys_33ms": [["LB"]]}, {"keys_33ms": [["1"]]},
                       {"keys_33ms": [["one"]]}, {"mouse": {"wheel": 1, "dx": 4}}):
            with self.assertRaises(ValueError):
                self.ctrl.apply_model(action, collect=goal)
        for bad in (dict(goal, item="stone"), dict(goal, target=True), dict(goal, target=65),
                    dict(goal, target=0), dict(goal, command="go"), {}):
            with self.assertRaises(ValueError):
                self.ctrl.apply_model({"keys_33ms": [["W"]]}, collect=bad)
        self.assertTrue(all(c.args[0] == {"type": "pause"}
                            for c in self.ctrl._request.call_args_list))

    def test_collect_preserves_only_host_constraints(self):
        goal = {"item": "oak_log", "target": 3}
        for action in ({"keys_33ms": [["LB"]] * 6}, {"keys_33ms": [["W", "Space"]]},
                       {"mouse": {"dx": 4}}):
            command, = self.ctrl.apply_model(dict(action, collect={"item": "stone"}), collect=goal)
            self.assertEqual(command["collect"], goal)
            self.assertEqual(command["type"], "model")

    def test_planner_key_not_inherited_by_bridge(self):
        with mock.patch.dict(os.environ, {"AUTOPLAY_QWEN_API_KEY": "mock-value"}), \
                mock.patch.object(mc_controller, "available", return_value={"ok": True, "node": "node"}), \
                mock.patch.object(mc_controller.Controller, "_read_line", return_value={"type": "ready"}), \
                mock.patch.object(subprocess, "Popen") as launch:
            controller = mc_controller.start()
            controller.stop()
            self.assertNotIn("AUTOPLAY_QWEN_API_KEY", launch.call_args.kwargs["env"])
            self.assertEqual(os.environ["AUTOPLAY_QWEN_API_KEY"], "mock-value")

    def test_empty_or_malformed_pauses(self):
        command, = self.ctrl.apply_model({"keys_33ms": [[], []]})
        self.assertEqual(command["type"], "pause")
        for bad in ({"keys_33ms": [["w"]] * 7}, {"mouse": {"dx": float("nan")}},
                    {"mouse": {"dy": 151}}, {"keys_33ms": [[{"code": "w"}]]}):
            with self.assertRaises(ValueError):
                self.ctrl.apply_model(bad)
        self.assertEqual(self.ctrl._request.call_count, 5)
        self.assertTrue(all(c.args[0]["type"] == "pause" for c in self.ctrl._request.call_args_list))

    def test_failed_ack_and_empty_map_stop(self):
        self.ctrl._request.return_value = {"ok": False, "reason": "aborted"}
        with self.assertRaisesRegex(RuntimeError, "aborted"):
            self.ctrl.apply_model({"keys_33ms": [["w"]]})
        self.ctrl._request.side_effect = [{"ok": False}, {"ok": True, "data": {"blocks": []}}]
        with self.assertRaisesRegex(RuntimeError, "world_not_ready"):
            self.ctrl.render_view("should-not-write.png")

    def test_request_consumes_buffered_lines_and_checks_matching_errors(self):
        ctrl = mc_controller.Controller(mock.Mock())
        ctrl._write = mock.Mock()
        ctrl._buf = '{"type":"warn"}\n{"id":1,"ok":true}\n{"type":"error","id":2,"message":"offline"}\n'
        self.assertTrue(ctrl._request({})["ok"])
        with self.assertRaisesRegex(RuntimeError, "offline"):
            ctrl._request({})

    @unittest.skipUnless(shutil.which("node"), "需 Node.js 执行模拟 bridge")
    def test_bridge(self):
        subprocess.run(["node", str(Path(__file__).with_name("test_mc_model_control.js"))],
                       check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
