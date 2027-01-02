#!/usr/bin/env python3
"""Minecraft 协议型控制器：Mineflayer bridge + 离屏 bot 视角（零键鼠、零桌面占用）。

设计约束：
  * 不调用 screencapture / cliclick / open，不激活任何窗口，不截用户桌面；
  * 视觉输入优先由 bridge 用 prismarine-viewer + 无头 Chrome 渲染 bot 视角离屏 PNG；
  * 离屏渲染不可用时，用 bot 结构化世界状态在内存里合成"状态示意图"（非真实画面），
    并写入日志的 viewMode/viewReason，绝不回退到截屏。
"""
import json
import math
import os
import re
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path



ROOT = Path.home() / ".dsh" / "team-game"
BRIDGE_DIR = ROOT / "minecraft" / "mineflayer-bridge"
BRIDGE_JS = Path(__file__).resolve().parent / "mc_bridge.js"
# 与 mc_bridge.js 的 CHROME 常量保持一致
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
NODE_CANDIDATES = (
    "/Users/claw/.workbuddy/binaries/node/platforms/darwin-arm64/versions/22.23.4-6/bin/node",
    "/opt/homebrew/bin/node",
    "/usr/local/bin/node",
)
READY_TIMEOUT = 30.0
REQUEST_TIMEOUT = 60.0

def _node_path():
    found = shutil.which("node")
    if found:
        return found
    for p in NODE_CANDIDATES:
        if Path(p).exists():
            return p
    return None


def _offscreen_ready():
    """离屏 3D 真实画面所需三项都在：prismarine-viewer / canvas 原生模块 / Chrome。"""
    viewer = (BRIDGE_DIR / "node_modules" / "prismarine-viewer").is_dir()
    canvas = (BRIDGE_DIR / "node_modules" / "canvas" / "build" / "Release" / "canvas.node").is_file()
    chrome = CHROME.exists()
    voxel = BRIDGE_DIR / "voxel"
    direct = ((voxel / "voxel.js").is_file() and
              (Path.home()/".minecraft/versions/26.1/26.1.jar").is_file() and
              all((voxel/"node_modules"/dep).is_dir() for dep in ("pngjs","adm-zip")))
    return direct or (viewer and canvas and chrome)


OFFSCREEN_HINT = (
    "可选：离屏 3D 真实画面需要 prismarine-viewer + canvas + Chrome：\n"
    f"cd {BRIDGE_DIR} && npm install prismarine-viewer canvas --no-audit --no-fund；"
    "并安装 Google Chrome。本机实测 Chrome headless rc=133/挂起、canvas.node 未产出，"
    "当前不可用；默认状态示意图模式无需这些。"
)


def available():
    """检查依赖并如实反映视觉模式；不自动安装，只给明确安装命令。

    ok 只代表状态示意图模式可用（node + mineflayer）；离屏 3D 另由 offscreenReady 表示。
    """
    node = _node_path()
    has_mineflayer = (BRIDGE_DIR / "node_modules" / "mineflayer").is_dir()
    offscreen = _offscreen_ready()
    base = {
        "node": node,
        "mineflayer": has_mineflayer,
        "offscreenReady": offscreen,
        "viewMode": "offscreen" if offscreen else "schematic",
        "offscreenHint": None if offscreen else OFFSCREEN_HINT,
    }
    if not node or not has_mineflayer:
        base.update({
            "ok": False,
            "hint": (f"状态示意图模式只需 Node + mineflayer：\n"
                     f"cd {BRIDGE_DIR} && npm install mineflayer"),
            "reason": "node 未找到" if not node else "mineflayer 未安装",
        })
        return base
    base.update({
        "ok": True,
        "bridge": str(BRIDGE_DIR),
        "hint": (None if offscreen else
                 "状态示意图模式只需 mineflayer（当前不是真实画面）"),
    })
    return base


# ---------------------------------------------------------------- 状态示意图（纯标准库）
FONT = {
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "B": ["11110", "10001", "10001", "11110", "10001", "10001", "11110"],
    "C": ["01111", "10000", "10000", "10000", "10000", "10000", "01111"],
    "D": ["11110", "10001", "10001", "10001", "10001", "10001", "11110"],
    "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
    "F": ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
    "G": ["01111", "10000", "10000", "10111", "10001", "10001", "01111"],
    "H": ["10001", "10001", "10001", "11111", "10001", "10001", "10001"],
    "I": ["11111", "00100", "00100", "00100", "00100", "00100", "11111"],
    "J": ["00111", "00010", "00010", "00010", "00010", "10010", "01100"],
    "K": ["10001", "10010", "10100", "11000", "10100", "10010", "10001"],
    "L": ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
    "M": ["10001", "11011", "10101", "10101", "10001", "10001", "10001"],
    "N": ["10001", "11001", "10101", "10011", "10001", "10001", "10001"],
    "O": ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
    "P": ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
    "Q": ["01110", "10001", "10001", "10001", "10101", "10010", "01101"],
    "R": ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
    "S": ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
    "T": ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
    "U": ["10001", "10001", "10001", "10001", "10001", "10001", "01110"],
    "V": ["10001", "10001", "10001", "10001", "10001", "01010", "00100"],
    "W": ["10001", "10001", "10001", "10101", "10101", "11011", "10001"],
    "X": ["10001", "10001", "01010", "00100", "01010", "10001", "10001"],
    "Y": ["10001", "10001", "01010", "00100", "00100", "00100", "00100"],
    "Z": ["11111", "00001", "00010", "00100", "01000", "10000", "11111"],
    "0": ["01110", "10011", "10011", "10101", "11001", "11001", "01110"],
    "1": ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
    "2": ["01110", "10001", "00001", "00010", "00100", "01000", "11111"],
    "3": ["11110", "00001", "00001", "01110", "00001", "00001", "11110"],
    "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
    "5": ["11111", "10000", "10000", "11110", "00001", "00001", "11110"],
    "6": ["01110", "10000", "10000", "11110", "10001", "10001", "01110"],
    "7": ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
    "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
    "9": ["01110", "10001", "10001", "01111", "00001", "00001", "01110"],
    ":": ["00000", "00100", "00100", "00000", "00100", "00100", "00000"],
    ".": ["00000", "00000", "00000", "00000", "00000", "01100", "01100"],
    "-": ["00000", "00000", "00000", "11111", "00000", "00000", "00000"],
    "/": ["00001", "00010", "00010", "00100", "01000", "01000", "10000"],
    "(": ["00010", "00100", "01000", "01000", "01000", "00100", "00010"],
    ")": ["01000", "00100", "00010", "00010", "00010", "00100", "01000"],
    ",": ["00000", "00000", "00000", "00000", "00100", "00100", "01000"],
    "=": ["00000", "00000", "11111", "00000", "11111", "00000", "00000"],
    "!": ["00100", "00100", "00100", "00100", "00100", "00000", "00100"],
    " ": ["00000"] * 7,
}


def _block_color(name):
    n = str(name or "air").lower()
    table = (
        ("grass", (96, 170, 80)), ("dirt", (130, 92, 58)), ("stone", (128, 130, 135)),
        ("water", (52, 110, 205)), ("sand", (218, 205, 135)), ("oak", (120, 88, 50)),
        ("log", (120, 88, 50)), ("wood", (150, 112, 66)), ("planks", (150, 112, 66)),
        ("cobble", (104, 104, 108)), ("gravel", (140, 138, 132)), ("bedrock", (48, 48, 52)),
        ("snow", (232, 240, 245)), ("ice", (165, 215, 240)), ("netherrack", (150, 62, 58)),
        ("lava", (235, 110, 40)), ("air", (26, 29, 36)),
    )
    for needle, color in table:
        if needle in n:
            return color
    h = zlib.crc32(n.encode("utf-8", "replace"))
    return (70 + h % 150, 70 + (h >> 8) % 150, 70 + (h >> 16) % 150)


def to_local(dx, dz, yaw):
    """世界偏移 (dx,dz) → bot 朝向局部坐标：右=+x，前=+y（图上向上）。"""
    return (dx * math.cos(yaw) + dz * math.sin(yaw),
            dx * math.sin(yaw) - dz * math.cos(yaw))


def _draw_schematic(state, path):
    """把 bot 结构化世界状态画成 1280x720 状态示意图（非真实画面）。"""
    w, h = 1280, 720
    buf = bytearray(bytes((22, 25, 32)) * (w * h))

    def rect(x, y, rw, rh, color):
        x, y, rw, rh = int(x), int(y), int(rw), int(rh)
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(w, x + rw), min(h, y + rh)
        if x1 <= x0 or y1 <= y0:
            return
        row = bytes(color) * (x1 - x0)
        for yy in range(y0, y1):
            off = (yy * w + x0) * 3
            buf[off:off + len(row)] = row

    def text(s, x, y, color=(220, 228, 238), scale=2):
        cx = x
        for ch in str(s).upper()[:110]:
            glyph = FONT.get(ch, FONT[" "])
            for gy, bits in enumerate(glyph):
                for gx, bit in enumerate(bits):
                    if bit == "1":
                        rect(cx + gx * scale, y + gy * scale, scale, scale, color)
            cx += 6 * scale

    def num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0

    # 把世界坐标旋转到以 bot 朝向为基准的局部坐标：右=+x，前=+y（图上向上）。
    # 这样模型看到的「上方」就是 W(forward)，「右方」就是 D(right)，与动作语义一致。
    yaw = num(state.get("yaw"))

    cell, radius = 27, 10
    gx0, gy0 = 24, 150
    rect(gx0 - 3, gy0 - 3, (2 * radius + 1) * cell + 6,
         (2 * radius + 1) * cell + 6, (44, 49, 60))
    for blk in state.get("blocks") or []:
        if not isinstance(blk, dict) or int(blk.get("y") or 0) != 0:
            continue
        bx, bz = int(blk.get("x") or 0), int(blk.get("z") or 0)
        lr, lf = to_local(bx, bz, yaw)
        rx, ry = int(round(lr)), int(round(lf))
        if abs(rx) > radius or abs(ry) > radius:
            continue
        rect(gx0 + (rx + radius) * cell, gy0 + (radius - ry) * cell,
             cell - 2, cell - 2, _block_color(blk.get("name")))
    # y=+1 齐头障碍：格子右上角亮色小方块，提示前方有墙需跳跃或转向
    for blk in state.get("blocks") or []:
        if not isinstance(blk, dict) or int(blk.get("y") or 0) != 1:
            continue
        bx, bz = int(blk.get("x") or 0), int(blk.get("z") or 0)
        lr, lf = to_local(bx, bz, yaw)
        rx, ry = int(round(lr)), int(round(lf))
        if abs(rx) > radius or abs(ry) > radius:
            continue
        rect(gx0 + (rx + radius) * cell + 13, gy0 + (radius - ry) * cell + 1,
             12, 12, (235, 240, 250))
    rect(gx0 + radius * cell - 3, gy0 + radius * cell - 3, cell + 2, cell + 2, (250, 246, 120))
    # 顶部白条 = bot 正前方（W 方向）
    rect(gx0 + radius * cell + 8, gy0 - 1, 11, 4, (240, 245, 255))
    hostile = ("zombie", "skeleton", "creeper", "spider", "enderman", "witch")
    for ent in state.get("entities") or []:
        if not isinstance(ent, dict):
            continue
        ex, ez = int(ent.get("x") or 0), int(ent.get("z") or 0)
        lr, lf = to_local(ex, ez, yaw)
        rx, ry = int(round(lr)), int(round(lf))
        if abs(rx) > radius or abs(ry) > radius:
            continue
        nm = str(ent.get("name") or "").lower()
        color = (236, 78, 78) if any(t in nm for t in hostile) else (196, 118, 230)
        rect(gx0 + (rx + radius) * cell + 9, gy0 + (radius - ry) * cell + 9, 10, 10, color)

    pos = state.get("pos") or {}
    stuck = int(num(state.get("stuckSteps")))
    escapes = int(num(state.get("escapeCount")))
    travel = num(state.get("travel"))
    text("BOT STATE MAP - NOT A REAL SCREENSHOT", 24, 22, (255, 190, 120), 2)
    text("VIEW ROTATED TO BOT FACING - FWD IS UP", 24, 45, (150, 220, 170), 1)
    text("POS %.1f,%.1f,%.1f" % (num(pos.get("x")), num(pos.get("y")), num(pos.get("z"))),
         24, 78)
    text("HP %d FOOD %d" % (int(num(state.get("health"))), int(num(state.get("food")))), 24, 108)
    px = 620
    text(f"BLOCKS {len(state.get('blocks') or [])} ENTITIES {len(state.get('entities') or [])}",
         px, 150)
    text("W=UP  S=DOWN  A=LEFT  D=RIGHT", px, 172, (150, 220, 170), 1)
    text("YELLOW=BOT GREEN=GRASS BROWN=DIRT WOOD", px, 194, (200, 208, 220), 1)
    text("BLUE=WATER GRAY=STONE RED=HOSTILE", px, 216, (200, 208, 220), 1)
    text("PURPLE=OTHER DARK=AIR WHITE=WALL", px, 238, (160, 168, 180), 1)
    text(f"TRAVEL={travel:.1f}", px, 258)
    hp = max(0.0, min(1.0, num(state.get("health")) / 20.0))
    rect(px, 346, 300, 22, (60, 64, 72))
    rect(px, 346, int(300 * hp), 22, (90, 200, 110))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(
            ">I", zlib.crc32(tag + data) & 0xffffffff)

    raw = b"".join(b"\x00" + buf[y * w * 3:(y + 1) * w * 3] for y in range(h))
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 6))
           + chunk(b"IEND", b""))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)
    return path


# ---------------------------------------------------------------- bridge 控制
class Controller:
    # 类级默认值：兼容绕过 __init__ 的单元测试构造
    _last_pos = None
    _travel = 0.0

    def __init__(self, proc, stderr_file=None):
        self.proc = proc
        self._stderr_file = stderr_file
        self._id = 0
        self._buf = ""       # 跨 select 累积的半行（bridge 可能分多次写一行 JSON）
        self._last_pos = None
        self._travel = 0.0

    def _fd(self):
        fn = getattr(self.proc.stdout, "fileno", None)
        return fn() if callable(fn) else self.proc.stdout

    def _write(self, obj):
        if self.proc.poll() is not None:
            raise RuntimeError("Mineflayer bridge 已退出")
        # 管道为二进制（text=False, bufsize=0）；自行编码并补换行。
        self.proc.stdin.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def _read_line(self, timeout):
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError("等待 Mineflayer bridge 响应超时")
            try:
                ready, _, _ = select.select([self.proc.stdout], [], [], left)
            except (OSError, ValueError):
                raise RuntimeError("Mineflayer bridge stdout 不可用")
            if not ready:
                continue
            try:
                chunk = os.read(self._fd(), 4096)
            except (OSError, ValueError):
                raise RuntimeError("Mineflayer bridge stdout 不可用")
            if not chunk:
                raise RuntimeError("Mineflayer bridge 连接关闭")
            self._buf += chunk.decode("utf-8", "replace")
            # 只有真正读到换行符才切出一行；半行继续攒，绝不调用阻塞的 readline()。
            while "\n" in self._buf:
                line, self._buf = self._buf.split("\n", 1)
                if not line.strip():
                    continue
                try:
                    msg = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if isinstance(msg, dict):
                    return msg

    def _drain_available(self):
        """非阻塞丢弃非请求消息，避免缓冲区堆积（poll 用，不阻塞等待）。"""
        try:
            ready, _, _ = select.select([self.proc.stdout], [], [], 0)
        except (OSError, ValueError):
            return
        if not ready:
            return
        try:
            chunk = os.read(self._fd(), 4096)
        except (OSError, ValueError):
            return
        if not chunk:
            return
        self._buf += chunk.decode("utf-8", "replace")
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if line.strip():
                try:
                    json.loads(line)   # 合法 JSON 行直接丢弃；非法行同样不回传
                except (ValueError, TypeError):
                    pass

    def _request(self, cmd, timeout=REQUEST_TIMEOUT):
        self._id += 1
        cid = self._id
        self._write(dict(cmd, id=cid))
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError("等待 Mineflayer bridge 响应超时")
            msg = self._read_line(left)
            if msg.get("id") == cid:
                return msg
            if msg.get("type") == "error":
                # fail-fast：bot 断线等错误不再当普通消息打印后空等到超时。
                raise RuntimeError(str(msg.get("message"))[:200])

    def _note_state(self, state):
        """攻略判据：相对锚点的净进展，而非帧间位移之和（避免来回抖动被算成探索）。"""
        if not isinstance(state, dict):
            return state
        pos = state.get("pos") or {}
        try:
            x, z = float(pos.get("x")), float(pos.get("z"))
        except (TypeError, ValueError):
            return state
        if self._last_pos is not None:
            self._travel += math.hypot(x-self._last_pos[0], z-self._last_pos[1])
        self._last_pos = x,z
        state["travel"] = round(self._travel,2)
        return state

    def perform(self, index):
        result = self._request({"type":"perform","index":index}, timeout=42)
        if result.get("type") != "receipt":
            raise RuntimeError("missing interaction receipt")
        return result

    def apply(self, action, *, gather=None):
        request = {"type":"input","action":{
            **({"continuous":True} if getattr(self,"continuous",False) is True else {}),
            "keys_33ms":action.get("keys_33ms") or [],
            "mouse":action.get("mouse") or {}}}
        # Only the observed candidate can constrain a dig. Never copy target
        # metadata or continuous-input flags from the actor's output.
        if gather is not None:
            request["gather"] = {"index": gather["index"], "name": gather["name"]}
        reply = self._request(request, timeout=12)
        if reply.get("type") != "inputResult":
            raise RuntimeError(reply.get("message","input acknowledgement missing"))
        self.last_input = reply
        return [] if reply["idle"] else [reply]

    def render_view(self, path):
        """离屏渲染 bot 视角；失败时用结构化状态合成示意图，绝不触屏。"""
        reason = None
        state = {}
        try:
            res = self._request({"type": "render", "path": str(path)}, timeout=45)
            if res.get("ok") and Path(res.get("path") or path).exists():
                try:
                    st = self._request({"type": "state"}, timeout=10)
                    if st.get("ok") and isinstance(st.get("data"), dict):
                        state = self._note_state(st["data"])
                except Exception:
                    pass
                return {"mode": "offscreen", "path": str(path), "reason": None, "state":state}
            reason = res.get("reason") or "bridge 未返回离屏画面"
        except RuntimeError:
            # bridge 显式报的 error（如 bot 已断开）属于连接级失败，必须 fail-fast，
            # 让 run_mineflayer 的异常捕获尽早返回非 0，而不是退化成空示意图继续跑。
            raise
        except Exception as e:
            reason = str(e)[:200]
        state = {}
        try:
            res = self._request({"type": "state"}, timeout=10)
            if res.get("ok") and isinstance(res.get("data"), dict):
                state = res["data"]
        except Exception:
            pass
        self._note_state(state)
        _draw_schematic(state, path)
        return {"mode": "schematic", "path": str(path), "reason": reason,"state":state}

    def poll(self):
        rc = self.proc.poll()
        if rc is None:
            self._drain_available()   # 非请求消息忽略，避免缓冲区堆积
        return rc

    def stop(self):
        try:
            self._write({"type": "stop"})
        except Exception:
            pass
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=2)
            except Exception:
                try:
                    self.proc.kill()
                    self.proc.wait(timeout=2)
                except Exception:
                    pass
        try:
            self.proc.stdout.close()   # 二进制流同样直接 close
        except Exception:
            pass
        self._buf = ""
        if self._stderr_file is not None:
            try:
                self._stderr_file.seek(0)
                tail = self._stderr_file.read()[-1200:]
                if tail.strip():
                    print(f"[mc-bridge stderr] {tail.strip()}", file=sys.stderr)
                self._stderr_file.close()
            except Exception:
                pass

    def __del__(self):
        try:
            if self.proc.poll() is None:
                self.stop()
        except Exception:
            pass


def start(host="127.0.0.1", port=25565, username="AutoPlayBot", *, survival=False):
    """启动 bridge 并等待 ready；超时/异常则终止进程并抛错，不留后台进程。"""
    avail = available()
    if not avail.get("ok"):
        raise RuntimeError(avail.get("hint") or "Mineflayer 依赖不可用")
    stderr_file = tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace")
    env = os.environ.copy()
    # .app bundle 里的 mc_bridge.js 位于 Resources，依赖装在项目的 bridge 目录；
    # 用 NODE_PATH 指向它，保证 bundle 启动也能 require 到 mineflayer。
    env["NODE_PATH"] = os.pathsep.join(
        [str(BRIDGE_DIR / "node_modules"), env.get("NODE_PATH", "")]).rstrip(os.pathsep)
    proc = subprocess.Popen(
        [avail["node"], str(BRIDGE_JS), "--host", str(host), "--port", str(port),
         "--username", str(username)] + (["--survival"] if survival else []),
        cwd=str(BRIDGE_DIR), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=stderr_file, text=False, bufsize=0, start_new_session=True)
    ctrl = Controller(proc, stderr_file)
    try:
        deadline = time.monotonic() + READY_TIMEOUT
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError(f"等待 Mineflayer ready 超时 {READY_TIMEOUT}s")
            msg = ctrl._read_line(left)
            if msg.get("type") == "ready":
                return ctrl
            if msg.get("type") == "error":
                raise RuntimeError(f"bridge 错误: {str(msg.get('message'))[:200]}")
    except Exception:
        ctrl.stop()
        raise


# ---------------------------------------------------------------- CLI（前置依赖检查，不联网、不启动游戏）
def _main():
    import argparse
    ap = argparse.ArgumentParser(description="Minecraft 协议控制器诊断")
    sub = ap.add_subparsers(dest="command")
    sub.add_parser("probe", help="检查 node + mineflayer 依赖，输出一行 JSON")
    args = ap.parse_args()
    if args.command == "probe":
        print(json.dumps(available(), ensure_ascii=False))
    else:
        ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(_main())
