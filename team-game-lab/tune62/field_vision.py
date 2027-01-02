"""向规划器补充当前野外画面的视觉证据。工作进程不持有游戏接口。"""

import atexit
import json
import logging
import math
import os
import select
import socket
import subprocess
import threading
import time
from pathlib import Path

BASE = Path.home() / ".dsh/team-game"
ROOT = BASE / "training/field-vision/v1"
PYTHON = Path.home() / ".workbuddy/binaries/python/envs/default/bin/python"
SCRIPT = Path(__file__).with_name("field_model.py").resolve()
LABELS = {
    "P": "玩家",
    "B": "蜂类",
    "L": "瓢虫",
    "D": "蒲公英",
    "A": "蚁类",
    "?": "未知",
}
COMPASS = ("右", "右下", "下", "左下", "左", "左上", "上", "右上")
TIMEOUT = 0.8
logger = logging.getLogger(__name__)


def describe(rows, shape):
    h, w = shape
    clues = []
    for obj in rows:
        label = LABELS[obj["label"]]
        x, y, r, b = obj["box"]
        if not all(type(v) is int for v in (x, y, r, b)) or not (
            0 <= x < r <= w and 0 <= y < b <= h
        ):
            raise ValueError("invalid bounding box")
        if obj["label"] == "?":
            continue
        dx, dy = (x + r - w) / 2, (y + b - h) / 2
        direction = COMPASS[round(math.atan2(dy, dx) * 4 / math.pi) % 8]
        distance = (
            "近"
            if math.hypot(dx, dy) / h < 0.25
            else "中"
            if math.hypot(dx, dy) / h < 0.42
            else "远"
        )
        clues.append(f"{direction}方（{distance}距离）疑似{label}")
    if not clues:
        return ""
    return "、".join(clues)


class Observer:
    def __init__(self):
        self.lock = threading.Lock()
        self.proc = None
        self.sock = None
        self.ready = False
        self.started = 0
        self.seq = 0
        self.retry = 0
        self.last_archive = {}
        self.latest = {}

    def status(self, slot):
        # 监控仅读最近一次摘要。过期提示不可用于下一次推理。
        when, summary = self.latest.get(slot, (-math.inf, ""))
        return summary if time.monotonic() - when <= 10 else ""

    def note(self, slot, text):
        self.latest[slot] = (time.monotonic(), text)

    def _start(self,scene=False):
        from compact_act_server import check_memory

        check_memory(loading=True)
        if not scene and not (ROOT / "reference.npz").is_file():
            raise FileNotFoundError("reference.npz")
        env = dict(
            os.environ,
            HF_HUB_OFFLINE="1",
            TRANSFORMERS_OFFLINE="1",
            HF_HUB_DISABLE_PROGRESS_BARS="1",
            TRANSFORMERS_VERBOSITY="error",
        )
        self.sock, child = socket.socketpair()
        with child:
            self.proc = subprocess.Popen(
                [str(PYTHON), "-I", "-B", "-u", str(SCRIPT), str(ROOT)] + (["--scene"] if scene else []),
                stdin=child,
                stdout=child,
                stderr=subprocess.DEVNULL,
                env=env,
            )
        self.started = time.monotonic()

    def _stop(self):
        if self.sock is not None:
            self.sock.close()
            self.sock = None
        self.ready = False
        proc, self.proc = self.proc, None
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    logger.warning("辅助识别进程正在退出")
            except ProcessLookupError:
                proc.poll()

    def close(self):
        with self.lock:
            self._stop()
            self.last_archive.clear()
            self.latest.clear()
            self.retry = 0

    def _line(self, deadline):
        buf = bytearray()
        while len(buf) < 8192:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError()
            self.sock.settimeout(remaining)
            part = self.sock.recv(8192)
            if not part:
                raise EOFError()
            buf.extend(part)
            if buf.endswith(b"\n"):
                return bytes(buf)
        raise ValueError("oversized result")

    def _infer(self, image, bars, region=None):
        scene = bars is None
        if self.proc is None:
            if scene:self._start(scene=True)
            else:self._start()
            return []
        if self.proc.poll() is not None:
            raise ChildProcessError()
        if not self.ready:
            if not select.select([self.sock], [], [], 0)[0]:
                if time.monotonic() - self.started > 60:
                    raise TimeoutError()
                return []
            if self._line(time.monotonic() + 0.1) != b"ready\n":
                raise ValueError("startup")
            self.ready = True
        self.seq += 1
        req = {"seq": self.seq, "shape": image.shape[:2], "bars": (bars or [])[:4], "scene": scene}
        if region:req["region"]=region
        header = json.dumps(req, allow_nan=False).encode() + b"\n"
        if len(header) > 2048:
            raise ValueError("invalid bars")
        budget=6 if region else TIMEOUT
        deadline = time.monotonic() + budget
        self.sock.settimeout(budget)
        self.sock.sendall(header + image.tobytes())
        reply = json.loads(self._line(deadline))
        if scene:
            import numpy as np
            v = np.frombuffer(bytes.fromhex(reply["vector"]),dtype="<f4")
            if (reply["seq"] != self.seq or len(v)!=384 or not np.isfinite(v).all()
                    or abs(float(np.linalg.norm(v))-1)>0.01):
                raise ValueError("invalid DINO feature")
            return (v,reply.get("region")) if region else v
        if reply["seq"] != self.seq or len(reply["objects"]) > 4:
            raise ValueError("unexpected frame")
        return reply["objects"]

    def scene(self,image,region=None):
        """Whole-frame comparison, no class bank, target assumption or world coordinates."""
        import cv2
        if not self.lock.acquire(blocking=False):
            return None
        try:
            if os.getenv("AUTOPLAY_FIELD_VISION")=="0" or (ROOT/"disabled").exists():
                self._stop()
                return None
            if time.monotonic()<self.retry:
                return None
            if image.ndim!=3 or image.shape[2]!=3 or str(image.dtype)!="uint8":
                return None
            # Preserve aspect-independent preprocessing used by Encoder.encode.
            result = self._infer(cv2.resize(image,(336,336),interpolation=cv2.INTER_AREA),None,region)
            return result if len(result) else None
        except Exception as exc:
            logger.warning("画面特征暂不可用（%s）",type(exc).__name__)
            self.retry=time.monotonic()+60
            self._stop()
            return None
        finally:
            self.lock.release()

    def _archive(self, slot, image, rows):
        # 与原有归档共享外置存储和容量保护。静态观测无动作，永不自动加入训练。
        now = time.monotonic()
        if (
            not any(r["refined"] for r in rows)
            or now - self.last_archive.get(slot, -math.inf) < 30
        ):
            return
        import training_storage

        sink = training_storage.sink
        if not sink or not sink.available():
            return
        import cv2

        ok, data = cv2.imencode(".png", image)
        if not ok:
            return
        frame = data.tobytes()
        sink.put(
            {
                "game": "florr",
                "slot": slot,
                "objective": {"task": "observe"},
                "route": {},
                "source": "fieldVision",
                "model": "sam2.1-tiny+dinov2-small/v1",
                "objects": rows,
                "action": None,
                "receipt": None,
            },
            frame,
            frame,
        )
        self.last_archive[slot] = now

    def observe(self, image, risk, slot):
        bars = risk.get("bars")
        if not bars:
            self.latest.pop(slot, None)
            return ""
        if not self.lock.acquire(blocking=False):
            return ""
        try:
            if (
                os.environ.get("AUTOPLAY_FIELD_VISION") == "0"
                or (ROOT / "disabled").exists()
            ):
                self.latest.clear()
                if self.proc is not None:
                    self._stop()
                return ""
            if time.monotonic() < self.retry:
                self.note(slot, "辅助识别暂不可用，沿用原规划")
                return ""
            if image.ndim != 3 or image.shape[2] != 3 or str(image.dtype) != "uint8":
                return ""
            h, w = image.shape[:2]
            if not (320 <= h <= 1440 and 320 <= w <= 2560):
                return ""
            started = time.monotonic()
            rows = self._infer(image, bars)
            if not rows:
                self.note(
                    slot,
                    "未找到有效候选"
                    if self.ready
                    else "正在加载 DINOv2 和 SAM 2.1，沿用原规划",
                )
                return ""
            clue = describe(rows, (h, w))
            import joy_trace
            joy_trace.event('scene.field',slot=slot,objects=rows,clue=clue)
            method = "DINOv2 + SAM 2.1" if any(o["sam"] for o in rows) else "DINOv2"
            elapsed = round(1000 * (time.monotonic() - started))
            self.note(slot, f"{method} · {elapsed} ms · {clue or '未确认目标'}")
            try:
                self._archive(slot, image, rows)
            except Exception:
                logger.warning("视觉样本写入失败", exc_info=True)
            if not clue:
                return ""
            return (
                "本帧视觉提示需看图复核。"
                + clue
                + "。玩家不作猎物，未知对象不要推定为弱怪。"
            )
        except Exception as exc:  # noqa: BLE001 - 可选模型故障不得中断游戏规划
            self.note(slot, "辅助识别暂不可用，沿用原规划")
            self.retry = time.monotonic() + 60
            logger.warning("野外辅助识别暂不可用，保留原规划（%s）", type(exc).__name__)
            self._stop()
            return ""
        finally:
            self.lock.release()


service = Observer()
atexit.register(service.close)
