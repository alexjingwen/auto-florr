"""离线校验本机原生协议，无需启动 MLX、模型或游戏。"""
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

if __package__:
    from . import lumine_protocol
else:
    import lumine_protocol

parse_action = lumine_protocol.parse_action


ROOT = Path.home() / ".dsh/team-game/lumine2"
CLIENT = ROOT / "src/Lumine2-main/client/lumine2_client/model/action_protocol.py"


def block(*slices, mouse="7 -2 1"):
    return "<|action_start|>" + "<|action_sep|>".join((mouse, *slices)) + "<|action_end|>"


class NativeProtocolTests(unittest.TestCase):
    def test_aliases_do_not_merge_or_repeat_slices(self):
        raw = "<|thought_start|>保留 w LMB<|thought_end|>" + block(
            "w LMB shift", "", "1 RMB", "mmb capslock", "altright ctrlright shiftright"
        )
        self.assertEqual(parse_action(raw), {
            "thought": "保留 w LMB",
            "mouse": {"dx": 7, "dy": -2, "wheel": 1},
            "keys_33ms": [["W", "LB", "Shift"], [], ["One", "RB"], ["MB", "Caps"],
                          ["RAlt", "RCtrl", "RShift"], []],
        })

    def test_wheel_and_empty_slices(self):
        result = parse_action(block("", mouse="0 0 -120"))
        self.assertEqual(result["mouse"]["wheel"], -120)
        self.assertEqual(result["keys_33ms"], [[]] * 6)
        self.assertEqual(len(lumine_protocol._NAMES), 89)

    def test_invalid_packet_rejected_in_full(self):
        for raw in (None, block(), block(*["W"] * 7), block("W", "unknown", "LB"),
                    block("LMB ctrl+w"), block("ArrowUp"), block("Ｋ"),
                    block("w", mouse="1_0 0 0"), block("w", mouse="0 -10001 0"),
                    block("", mouse="0 0 121"), block("W") + block("LB"),
                    block("W") + " extra", block("W")[:-1]):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_action(raw)

    @unittest.skipUnless(CLIENT.is_file() and (ROOT / "mini_demo.py").is_file(),
                         "未安装本机 Lumine2 参考解析器")
    def test_installed_parser_and_official_aliases(self):
        def load(path):
            spec = importlib.util.spec_from_file_location(path.stem, path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

        with patch.object(sys, "path", sys.path.copy()), patch.dict(sys.modules):
            client = load(CLIENT)
            sys.modules["action_protocol"] = client
            native = load(ROOT / "mini_demo.py")
            original = native.parse_action
            lumine_protocol.install(native)
            self.assertEqual(set(client.FORMAT_MAPPING), set(lumine_protocol._NAMES))
            for name, canonical in client.FORMAT_MAPPING.items():
                with self.subTest(key=name):
                    self.assertEqual(native.parse_action(block(name)), original(block(name)))
                    for alias in (name, canonical, name.swapcase(), canonical.swapcase()):
                        result = native.parse_action(block(alias))
                        self.assertEqual(client.canonical_key(result["keys_33ms"][0][0]), canonical)


if __name__ == "__main__":
    unittest.main()
