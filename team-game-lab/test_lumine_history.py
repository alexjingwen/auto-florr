"""MLX 请求与分片发现的离线回归，只使用模拟 HTTP 和临时文件。"""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import models  # noqa: E402


class LumineHistoryTests(unittest.TestCase):
    @patch.object(models, "http_json")
    def test_incomplete_pairs_never_reach_the_service(self, post):
        for frames, history in ((["a", "b"], None), (["a", "b", "c"], ["one"]),
                                (["a", "b"], [" "]), (["a", "b"], [{}]),
                                (["a", "b"], "raw action")):
            with self.subTest(history=history), self.assertRaises(ValueError):
                models.decide_mlx(frames, "goal", history)
        post.assert_not_called()

    @patch.object(models, "http_json", return_value={"action": {}})
    def test_valid_pairs_and_single_frame_keep_the_existing_protocol(self, post):
        history = ["one", "two"]
        models.decide_mlx(["a", "b", "c"], "goal", history, endpoint="mock://act",
                          mode="Instant", temperature=0.3, timeout=9)
        post.assert_called_once_with("mock://act", {
            "frames": ["a", "b", "c"], "instruction": "goal", "history": history,
            "mode": "Instant", "temperature": 0.3, "maxTokens": 96}, timeout=9)
        models.decide_mlx(["c"], "goal", history)
        self.assertEqual(post.call_args.args[1]["history"], [])
        self.assertEqual(history, ["one", "two"])

    @patch.object(models, "http_json", side_effect=TimeoutError)
    def test_failed_request_is_not_replayed_as_a_single_frame(self, post):
        with self.assertRaises(TimeoutError):
            models.decide_mlx(["a", "b"], "goal", ["one"])
        post.assert_called_once()


class LumineWeightTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / "config.json").write_text("{}", encoding="utf-8")
        self.index = self.root / "model.safetensors.index.json"
        self.shard = self.root / "model.safetensors"
        paths = patch.multiple(models, LUMINE2=self.root, MODELS_DIR=self.root / "other")
        paths.start()
        self.addCleanup(paths.stop)

    def ready(self):
        return models.mlx_models()[0]["ready"]

    def test_empty_directory_and_zero_byte_files_are_not_weights(self):
        self.assertFalse(self.ready())
        self.shard.mkdir()
        self.assertFalse(self.ready())
        self.shard.rmdir()
        self.shard.touch()
        self.assertFalse(self.ready())
        self.shard.write_bytes(b"fixture")
        self.assertTrue(self.ready())

    def test_broken_index_cannot_fall_back_to_unlisted_weights(self):
        self.shard.write_bytes(b"fixture")
        for text in ("{", "{}", '{"weight_map":{}}', '{"weight_map":{"a":null}}',
                     '{"weight_map":{"a":"config.json"}}'):
            self.index.write_text(text, encoding="utf-8")
            with self.subTest(index=text):
                self.assertFalse(self.ready())

    def test_every_indexed_shard_must_be_nonempty(self):
        other = self.root / "other.safetensors"
        self.shard.write_bytes(b"fixture")
        self.index.write_text(json.dumps({"weight_map": {
            "a": self.shard.name, "b": other.name, "c": self.shard.name}}), encoding="utf-8")
        self.assertFalse(self.ready())
        other.touch()
        self.assertFalse(self.ready())
        other.write_bytes(b"fixture")
        self.assertTrue(self.ready())


if __name__ == "__main__":
    unittest.main()
