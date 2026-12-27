"""不下载模型。用真实本地 HTTP、临时 PNG 和模拟的 MLX 生成器验证协议。"""
import http.client
import importlib.util
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import lumine_mlx as lm


IDLE = lm.START + "0 0 0" + lm.SEP * 6 + lm.END
WALK = IDLE.replace(lm.END, " W" + lm.END)


class ProtocolTest(unittest.TestCase):
    def test_six_slices(self):
        self.assertEqual(lm.parse_action(IDLE)["keys_33ms"], [[] for _ in range(6)])
        self.assertEqual(lm.parse_action(WALK)["keys_33ms"][-1], ["W"])
        raw = lm.START + "-12 9 -1" + lm.SEP + "W Shift" + lm.SEP * 5 + " LB One" + lm.END
        act = lm.parse_action(raw + "<|im_end|>\n")
        self.assertEqual(act["keys_33ms"], [["W", "Shift"], [], [], [], [], ["LB", "1"]])
        self.assertEqual(act["mouse"], {"dx": -12, "dy": 9, "wheel": -1})

    def test_fail_closed(self):
        for raw in (None, "W", IDLE + WALK, WALK[:-1], IDLE.replace(lm.SEP, "", 1),
                    WALK.replace(" W", " fake"), IDLE.replace("0 0", "nan 0"), IDLE.replace("0 0", "152 0")):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                lm.parse_action(raw)

    def test_engine_options_and_tokens(self):
        vlm = Mock()
        tokenizer = Mock()
        tokenizer.encode.return_value = [1]
        processor = Mock(tokenizer=tokenizer)
        processor.apply_chat_template.return_value = "prompt"
        vlm.load.return_value = ("model", processor)
        vlm.generate.return_value = SimpleNamespace(text=WALK)
        with tempfile.TemporaryDirectory() as td, patch.dict(sys.modules, mlx_vlm=vlm), patch.dict(os.environ):
            model_dir = Path(td)
            (model_dir / "config.json").write_text('{"model_type":"qwen3_5"}')
            (model_dir / "model.safetensors").touch()
            infer = lm.load_engine(model_dir)
            self.assertEqual(infer(["turn"], ["image"], 48), WALK)
            vlm.load.assert_called_once_with(str(model_dir.resolve()), trust_remote_code=False)
            vlm.generate.assert_called_once_with("model", processor, "prompt<|im_start|>assistant\n",
                image=["image"], max_tokens=48, temperature=0.0, skip_special_tokens=False)
            (model_dir / "config.json").write_text('{"model_type":"qwen3_5","model_file":"custom.py"}')
            with self.assertRaises(RuntimeError):
                lm.load_engine(model_dir)
            vlm.load.assert_called_once()


@unittest.skipUnless(importlib.util.find_spec("PIL"), "PNG integration requires Pillow")
class LoopbackTest(unittest.TestCase):
    def setUp(self):
        from PIL import Image
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.runs = self.root / "app/runs"
        self.frame = self.runs / "mc-01/frame-00.png"
        self.frame.parent.mkdir(parents=True)
        Image.new("RGB", (64, 36), "green").save(self.frame)
        self.payload = {"frames": [str(self.frame)], "instruction": "走到树前", "history": []}
        self.server = lm.Server(0, self.runs, lambda: Mock(return_value=WALK))
        thread = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join, 1)
        self.addCleanup(self.server.shutdown)

    def request(self, data=None, origin=None):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=5)
        try:
            if data is None:
                conn.request("GET", "/")
            else:
                headers = {"Content-Type": "application/json"}
                if origin:
                    headers["Origin"] = origin
                conn.request("POST", "/act", json.dumps(data), headers)
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def test_health_inference_and_history(self):
        self.assertTrue(self.request()[1]["loaded"])
        status, result = self.request(self.payload)
        self.assertEqual(status, 200)
        self.assertEqual(result["raw"], WALK)
        self.assertEqual(result["action"]["keys_33ms"][-1], ["W"])
        history = [WALK] * 3
        data = dict(self.payload, frames=[str(self.frame)] * 4, history=history, maxTokens=1000)
        self.assertEqual(self.request(data)[0], 200)
        messages, images, tokens = self.server.infer.call_args.args
        self.assertEqual([m["role"] for m in messages], ["system"] + ["user", "assistant"] * 3 + ["user"])
        self.assertEqual([m["content"] for m in messages if m["role"] == "assistant"], history)
        self.assertEqual([i.size for i in images], [(800, 448)] * 4)
        self.assertEqual(tokens, 96)
        self.server.infer.return_value = "invalid"
        status, result = self.request(self.payload)
        self.assertEqual(status, 200)
        self.assertIsNone(result["action"])
        self.assertTrue(result["parseError"])

    def test_busy_service_still_reports_health(self):
        with self.server.busy:
            self.assertEqual(self.request(self.payload)[0], 503)
            self.assertTrue(self.request()[1]["loaded"])
        self.server.infer.assert_not_called()

    def test_bad_requests_do_not_start_inference(self):
        data = dict(self.payload, history=[IDLE])
        status, error = self.request(data)
        self.assertEqual(status, 400)
        self.assertIn("history/frames mismatch", error["error"])
        self.assertEqual(self.request(self.payload, "https://example.org")[0], 403)
        bad = self.frame.with_name("frame-02.png")
        bad.write_bytes(b"invalid")
        other = self.root / "frame-99.png"
        other.write_bytes(self.frame.read_bytes())
        link = self.frame.with_name("frame-03.png")
        link.symlink_to(other)
        for name in (other, bad, link, "https://example.org/frame-00.png", "../frame-00.png"):
            with self.subTest(path=name):
                self.assertEqual(self.request(dict(self.payload, frames=[str(name)]))[0], 400)
        self.server.infer.assert_not_called()


if __name__ == "__main__":
    unittest.main()
