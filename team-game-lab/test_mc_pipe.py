"""用本地管道验证 Mineflayer 的 JSON 行协议，无需启动游戏或 Node。"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from mc_controller import Controller


class BridgePipeTests(unittest.TestCase):
    def setUp(self):
        source, sink = os.pipe()
        stdout = os.fdopen(source, "rb", buffering=0)
        self.sender = os.fdopen(sink, "wb", buffering=0)
        self.addCleanup(stdout.close)
        self.addCleanup(self.sender.close)
        self.ctrl = Controller(SimpleNamespace(stdout=stdout, poll=lambda: 0))

    def test_warning_and_ready_in_one_write(self):
        self.sender.write(b'{"type":"warn"}\n{"type":"ready"}\n')
        self.assertEqual(self.ctrl._read_line(.5), {"type": "warn"})
        with patch("mc_controller.select.select", side_effect=AssertionError("不应再次等待")):
            self.assertEqual(self.ctrl._read_line(.5), {"type": "ready"})

    def test_request_skips_noise_and_old_reply_in_same_packet(self):
        self.sender.write(b'\nnot json\n[]\n{"id":0}\n{"type":"stateResult","id":1}\n')
        with patch.object(self.ctrl, "_write") as send:
            msg = self.ctrl._request({"type": "state"}, timeout=.15)
        self.assertEqual(msg, {"id": 1, "type": "stateResult"})
        send.assert_called_once_with({"id": 1, "type": "state"})

    def test_error_with_matching_id_fails_immediately(self):
        self.sender.write('{"type":"error","id":1,"message":"已断开"}\n'.encode())
        with patch.object(self.ctrl, "_write"), self.assertRaisesRegex(RuntimeError, "已断开"):
            self.ctrl._request({"type": "state"}, timeout=.15)

    def test_utf8_split_across_reads(self):
        self.sender.write('{"message":"采集原木🌲"}\n'.encode())
        read = os.read
        with patch("mc_controller.os.read", side_effect=lambda fd, size: read(fd, 1)):
            self.assertEqual(self.ctrl._read_line(.5), {"message": "采集原木🌲"})

    def test_drain_keeps_partial_utf8_for_next_read(self):
        packet = '{"message":"矿石"}\n'.encode()
        split = packet.index("矿".encode()) + 1
        self.sender.write(b'{"type":"warn"}\n' + packet[:split])
        self.ctrl._drain_available()
        self.sender.write(packet[split:])
        self.assertEqual(self.ctrl._read_line(.5), {"message": "矿石"})

    def test_incomplete_line_times_out_and_can_finish_later(self):
        self.sender.write(b'{"type":"rea')
        with self.assertRaises(TimeoutError):
            self.ctrl._read_line(.03)
        self.sender.write(b'dy"}\n')
        self.assertEqual(self.ctrl._read_line(.5), {"type": "ready"})

    def test_complete_replies_precede_eof_and_unfinished_tail_is_rejected(self):
        self.sender.write(b'{"id":1}\n{"id":2}\n{"id":3}')
        self.sender.close()
        self.assertEqual(self.ctrl._read_line(.5), {"id": 1})
        self.assertEqual(self.ctrl._read_line(.5), {"id": 2})
        with self.assertRaisesRegex(RuntimeError, "连接关闭"):
            self.ctrl._read_line(.5)


if __name__ == "__main__":
    unittest.main()
