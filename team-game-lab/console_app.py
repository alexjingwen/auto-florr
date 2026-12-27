#!/usr/bin/env python3
"""AutoPlay — 自动玩游戏。

界面三件事：
  1. 模型选择（MLX 本地 / Ollama，标明能否看图、能否驱动）
  2. 游戏对象选择：本地游戏（自动检测已安装的）/ 游戏网页（内置 + 自己加网址）
  3. 运行状态与日志

内部路由：
  本地游戏 → desktop_play.py（截图 → 所选模型决策 → 键鼠执行）
  游戏网页 → autoplay.py（v2 通用探测 / FPS 确定性瞄准）

零额外依赖：Python 标准库 + tkinter。
"""
import atexit
import fcntl
import json
import os
import queue
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from mc_guide import MC_AUTO_INSTRUCTION

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, messagebox, filedialog

SRC_DIR = Path(__file__).resolve().parent          # 脚本目录（开发态或 .app bundle 内）
ROOT = Path.home() / ".dsh" / "team-game"
APP_DIR = ROOT / "app"                             # 状态/锁/运行产物固定写项目目录，不污染 bundle
STATE_FILE = APP_DIR / ".service-state.json"
LOCK_FILE = APP_DIR / ".app.lock"
MAX_LOG_LINES = 2000                       # 运行日志最多保留的行数，防止无限增长
KNOWN_SCRIPTS = ("console_app", "autoplay", "desktop_play", "mc_bridge")  # 孤儿归属校验用


def _in_bundle(name, fallback):
    p = SRC_DIR / name
    return p if p.exists() else Path(fallback)


AUTOPLAY = _in_bundle("autoplay.py", ROOT / "app" / "autoplay.py")
DESKTOP_PLAY = _in_bundle("desktop_play.py", ROOT / "app" / "desktop_play.py")
LOCALGAMES = _in_bundle("localgames.py", ROOT / "app" / "localgames.py")
WEBGAMES = _in_bundle("webgames.py", ROOT / "app" / "webgames.py")
MODELS = _in_bundle("models.py", ROOT / "app" / "models.py")
MC_CONTROLLER = _in_bundle("mc_controller.py", ROOT / "app" / "mc_controller.py")
MC_SERVER = _in_bundle("mc_server.py", ROOT / "app" / "mc_server.py")

PY = sys.executable
# MLX 权重（mlx_vlm）装在 modelscope-env，系统 / launcher 的 python3 没有该依赖
_MLX_PY = Path.home() / "modelscope-env/bin/python"
MLX_PY = os.environ.get("AUTOPLAY_MLX_PY") or (str(_MLX_PY) if _MLX_PY.exists() else PY)
NODE = shutil.which("node") or str(Path.home() / ".workbuddy/binaries/node/platforms/darwin-arm64/versions/22.23.4-6/bin/node")
EGO = shutil.which("ego-browser") or str(Path.home() / ".local/bin/ego-browser")
CLICLICK = shutil.which("cliclick") or "/opt/homebrew/bin/cliclick"

ENV = os.environ.copy()
# 沙箱会用 PYTHONPATH 注入 sitecustomize 代理，子进程脱离宿主会话后读文件会失败
# （表现为静态服务 404、推理服务 500）。子进程一律不带它。
ENV.pop("PYTHONPATH", None)
ENV.pop("PYTHONSTARTUP", None)
# 仅规划任务的 Python 进程需要千问凭据。模型服务、探测脚本与其他游戏不继承。
ENV.pop("AUTOPLAY_QWEN_API_KEY", None)
_path = [str(Path(NODE).parent), str(Path(EGO).parent), str(Path(CLICLICK).parent), ENV.get("PATH", "")]
ENV["PATH"] = os.pathsep.join(dict.fromkeys(_path))

# 简洁现代浅色 palette：浅灰底 → 白面板 → 白卡片；层级靠 1px 边框与留白区分，
# 语义色只用于圆点/文字/按钮，整卡不染色。单一强调色靛蓝。
BG = "#F6F7F9"          # 应用底色（最底）
PANEL = "#FFFFFF"       # 主面板白色
PANEL2 = "#FFFFFF"      # 卡片白色
CARD_SEL = "#FFFFFF"    # 选中卡片（白底，靠靛蓝边框区分）
FIELD = "#FFFFFF"       # 输入框 / 下拉框（白底）
TERM_BG = "#FCFCFD"     # 日志面板（极浅灰）
DIVIDER = "#EEF0F3"     # 细分隔线
BORDER = "#E6E8EC"      # 卡片描边
TEXT = "#1F2430"        # 主文本
SUB = "#6B7280"         # 次要文本
BLUE = "#4F46E5"        # 唯一强调色：靛蓝
GREEN = "#10B981"       # 成功绿
RED = "#DC2626"         # 错误红
YELLOW = "#D97706"      # 警告黄
TEAL = "#4338CA"        # 点缀（日志标题/主按钮悬停，靛蓝深一档）
TS = "#9CA3AF"          # 弱提示 / 日志时间戳
ON_ACCENT = "#FFFFFF"   # 强调按钮上的白字
RED_HI = "#B91C1C"      # 停止按钮悬停（深红）
FONT = "PingFang SC"
MONO = "Menlo"

ADVANCED = {
    "自检": [
        ("环境自检", f'"{PY}" "{SRC_DIR / "console_app.py"}" --selfcheck', str(ROOT)),
    ],
    "引擎测试": [
        ("v2 动作单测", "node test-actions.mjs", str(ROOT / "v2")),
        ("Lumine2 工具单测", "node test-tools.mjs", str(ROOT / "lumine2")),
        ("Hybrid 瞄准单测", "node test-aim.mjs", str(ROOT / "hybrid")),
        ("v3 回归门", "node gate.mjs", str(ROOT / "v3")),
    ],
    "模型/游戏": [
        ("扫描模型", f'"{PY}" "{MODELS}" list', str(APP_DIR)),
        ("扫描本地游戏", f'"{PY}" "{LOCALGAMES}" scan', str(APP_DIR)),
    ],
}

REPORTS = [
    ("项目总览", ROOT / "FINDINGS.md"),
    ("灭灯/扫雷 v2 发现", ROOT / "v2/FINDINGS-v2.md"),
    ("3D 射击对照", ROOT / "hybrid/FINDINGS-hybrid10.md"),
    ("Minecraft 测试", ROOT / "minecraft/FINDINGS-mc.md"),
    ("论文精读", ROOT / "papers/FINDINGS-papers.md"),
]


# ---------------------------------------------------------------- 现代圆角按钮
class ModernButton(tk.Canvas):
    """Canvas 自绘圆角按钮，取代 ttk.Button 的默认方角硬边框。

    - 兼容 pack/grid（继承 Canvas）；兼容 .config(state=, text=, command=)；
      容忍旧调用里的 style=/width=/padding= 等 ttk 参数而不报错。
    - 尺寸按文字宽度自适应，<Configure> 时重绘，避免高分屏/字体变化错位。
    - 只做 hover 换色，无动画；disabled 不触发命令也不 hover。
    """

    _H = 32           # 按钮高度（30-34 区间）
    _PAD = 16         # 左右内边距（14-18 区间）
    _R = 8            # 圆角半径

    # variant -> (fill, hover, fg, border, font_size, bold)
    _STYLES = {
        "primary":      (BLUE,      TEAL,      ON_ACCENT, BLUE,      12, True),
        "secondary":    (PANEL2,    "#F3F4F6", TEXT,      "#D1D5DB", 12, False),
        "danger":       (RED,       RED_HI,    ON_ACCENT, RED,       12, True),
        "ghost":        (PANEL,     "#EEF0F3", SUB,       PANEL,     11, False),
        "tab_active":   ("#EEF2FF", "#E0E7FF", BLUE,      "#EEF2FF", 12, True),
        "tab_inactive": (PANEL,     "#F3F4F6", SUB,       PANEL,     12, False),
    }
    # 旧 ttk style 名 -> variant，保证 switch_mode 等既有调用无需改动
    _TTK_STYLE_MAP = {
        "TButton": "secondary", "Accent.TButton": "primary",
        "Stop.TButton": "danger", "Ghost.TButton": "ghost",
        "TabOn.TButton": "tab_active", "TabOff.TButton": "tab_inactive",
    }

    def __init__(self, master, text="", command=None, variant="secondary",
                 state="normal", style=None, width=None, padding=None, **kw):
        if style is not None:                       # 容忍并映射旧 ttk style
            variant = self._TTK_STYLE_MAP.get(str(style), variant)
        if variant not in self._STYLES:
            variant = "secondary"
        self._variant = variant
        self._text = str(text)
        self._command = command
        self._state = "disabled" if str(state) == "disabled" else "normal"
        self._hover = False
        self._pressed = False
        self._cw = self._ch = 0   # 绘制缓存；不能叫 _w/_h，那是 tk 控件路径
        self._font = self._make_font()
        # 画布底色取当前界面统一白面板，圆角外露部分与父容器一致；容忍外部覆盖。
        kw.setdefault("bg", PANEL)
        kw.setdefault("highlightthickness", 0)
        kw.setdefault("bd", 0)
        kw.setdefault("relief", "flat")
        kw.setdefault("takefocus", 0)
        super().__init__(master, width=self._measure(), height=self._H, **kw)
        tk.Canvas.configure(self, cursor="hand2" if self._state != "disabled" else "arrow")
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Configure>", self._draw)
        self._draw()

    def _make_font(self):
        _, _, _, _, size, bold = self._STYLES[self._variant]
        return tkfont.Font(family=FONT, size=size,
                           weight="bold" if bold else "normal")

    def _measure(self):
        return max(44, self._font.measure(self._text) + 2 * self._PAD)

    # ---------- 事件 ----------
    def _on_enter(self, _evt=None):
        if self._state == "disabled":
            return
        self._hover = True
        self._draw()

    def _on_leave(self, _evt=None):
        self._pressed = False
        if self._hover:
            self._hover = False
            self._draw()

    def _on_press(self, _evt=None):
        if self._state == "disabled":
            return
        self._pressed = True

    def _on_release(self, _evt=None):
        if self._state == "disabled" or not self._pressed:
            return
        self._pressed = False
        if callable(self._command):
            self._command()      # 一次点击 → 一次回调

    # ---------- 兼容调用 ----------
    def config(self, **kw):
        if "style" in kw:
            v = self._TTK_STYLE_MAP.get(str(kw.pop("style")))
            if v:
                self._variant = v
                self._font = self._make_font()
        if "variant" in kw:
            v = kw.pop("variant")
            if v in self._STYLES:
                self._variant = v
                self._font = self._make_font()
        for k in ("width", "padding"):              # 忽略 ttk 尺寸参数
            kw.pop(k, None)
        if "text" in kw:
            self._text = str(kw.pop("text"))
        if "command" in kw:
            self._command = kw.pop("command")
        if "state" in kw:
            self._state = "disabled" if str(kw.pop("state")) == "disabled" else "normal"
            tk.Canvas.configure(self, cursor="hand2" if self._state != "disabled" else "arrow")
            if self._state == "disabled":
                self._hover = self._pressed = False
        if kw:
            try:
                tk.Canvas.configure(self, **kw)
            except tk.TclError:
                pass
        self._draw()
        return self

    configure = config

    def cget(self, key):
        if key == "state":
            return self._state
        if key == "text":
            return self._text
        if key == "command":
            return self._command
        return tk.Canvas.cget(self, key)

    # ---------- 绘制 ----------
    def _draw(self, _evt=None):
        w, h = self._measure(), self._H
        self.delete("all")
        fill, hover, fg, border, _, _ = self._STYLES[self._variant]
        if self._state == "disabled":
            fill, fg, border = "#E5E7EB", TS, "#E5E7EB"
        elif self._hover:
            fill = hover
        self._round_rect(w, h, self._R, fill, border)
        self.create_text(w / 2, h / 2, text=self._text, font=self._font, fill=fg)
        if w != self._cw or h != self._ch:           # 尺寸变了才 configure，避免 Configure 循环
            self._cw, self._ch = w, h
            tk.Canvas.configure(self, width=w, height=h)

    def _round_rect(self, w, h, r, fill, outline):
        """两条矩形 + 四个 pieslice 拼出圆角矩形，macOS Tk 稳定；带 1px 描边。"""
        r = min(r, h / 2, w / 2)
        self.create_rectangle(r, 0, w - r, h, fill=fill, outline="")
        self.create_rectangle(0, r, w, h - r, fill=fill, outline="")
        for x0, y0, x1, y1, start in (
                (0, 0, 2 * r, 2 * r, 90),
                (w - 2 * r, 0, w, 2 * r, 0),
                (0, h - 2 * r, 2 * r, h, 180),
                (w - 2 * r, h - 2 * r, w, h, 270)):
            self.create_arc(x0, y0, x1, y1, start=start, extent=90,
                            style="pieslice", fill=fill, outline="")
        if outline and outline != fill:
            for x0, y0, x1, y1, start in (
                    (0, 0, 2 * r, 2 * r, 90),
                    (w - 2 * r, 0, w, 2 * r, 0),
                    (0, h - 2 * r, 2 * r, h, 180),
                    (w - 2 * r, h - 2 * r, w, h, 270)):
                self.create_arc(x0, y0, x1, y1, start=start, extent=90,
                                style="arc", outline=outline)
            self.create_line(r, 0, w - r, 0, fill=outline)
            self.create_line(r, h, w - r, h, fill=outline)
            self.create_line(0, r, 0, h - r, fill=outline)
            self.create_line(w, r, w, h - r, fill=outline)


# ---------------------------------------------------------------- 单实例守卫
def _pid_alive(pid):
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
        return True
    except (ProcessLookupError, ValueError):
        return False
    except PermissionError:
        return True


class SingleInstance:
    """文件锁 + PID 校验：保证同一时刻只有一个实例在跑。"""

    def __init__(self, path=LOCK_FILE):
        self.path = Path(path)
        self.fd = None

    def acquire(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fd = open(self.path, "a+")
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.fd.seek(0)
            raw = self.fd.read().strip()
            old_pid = int(raw) if raw.isdigit() else None
            if _pid_alive(old_pid):
                self._activate_existing(old_pid)
                return False
            self.fd.close()
            self.fd = None
            return self.acquire()
        self.fd.seek(0)
        self.fd.truncate()
        self.fd.write(str(os.getpid()))
        self.fd.flush()
        atexit.register(self.release)
        return True

    @staticmethod
    def _activate_existing(pid):
        try:
            subprocess.run(["osascript", "-e",
                            f'tell application "System Events" to set frontmost of '
                            f'(first process whose unix id is {pid}) to true'],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3, env=ENV)
        except Exception:
            pass

    def release(self):
        if self.fd:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_UN)
                self.fd.close()
            except Exception:
                pass
            self.fd = None
        try:
            raw = self.path.read_text().strip() if self.path.exists() else ""
            if raw == str(os.getpid()):
                self.path.unlink(missing_ok=True)
        except Exception:
            pass


def port_open(port, host="127.0.0.1"):
    try:
        with socket.create_connection((host, port), timeout=0.3):
            return True
    except Exception:
        return False


def mlx_service_cmd(model):
    """优先兼容原工程。缺少外置脚本时使用仓库自带的离线服务。"""
    directory = ROOT / "lumine2"
    workflow = directory / "workflow.py"
    if (model or {}).get("id") not in (None, "mlx:lumine2"):
        raise ValueError("内置推理服务仅支持 MLX Lumine 2，请选择对应模型")
    if workflow.is_file():
        return [MLX_PY, str(workflow), "serve", "--port", "8909"]
    if not (directory / "config.json").is_file() or not (model or {}).get("ready"):
        raise FileNotFoundError(f"未找到完整的 Lumine 2 MLX 权重，请检查 {directory}")
    return [MLX_PY, str(SRC_DIR / "lumine_mlx.py"), "--model-dir", str(directory), "--port", "8909"]


def service_health():
    try:
        with urllib.request.urlopen("http://127.0.0.1:8909/", timeout=1) as r:
            return json.loads(r.read())
    except Exception:
        return None


def static_ok():
    try:
        with urllib.request.urlopen("http://127.0.0.1:8899/lights.html", timeout=1.2) as r:
            return r.status == 200
    except Exception:
        return False


def ollama_tags():
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1.2) as r:
            return json.loads(r.read()).get("models", [])
    except Exception:
        return None


def run_json(script, *args, timeout=25):
    """调用同目录脚本拿 JSON（扫描类操作）。"""
    try:
        p = subprocess.run([PY, str(script), *args], capture_output=True, text=True,
                           timeout=timeout, env=ENV, cwd=str(APP_DIR))
        if p.returncode != 0:
            return None
        return json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:
        return None


# ---------------------------------------------------------------- 命令构造（纯函数，便于单测）
_MC_HOST_RE = re.compile(r"^[A-Za-z0-9.:-]+$")


def valid_mc_host(host):
    """MC 服地址白名单：字母数字、点、连字符、冒号（IPv6）；空格/引号/斜杠一律拒绝。"""
    return bool(_MC_HOST_RE.fullmatch(str(host or "").strip()))


def mc_control_args(policy, frames):
    if policy not in ("legacy", "model", "observe"):
        raise ValueError("未知 MC 控制方式")
    if type(frames) is not int or not 1 <= frames <= 4:
        raise ValueError("MLX 历史窗口必须为 1 到 4 帧")
    return ["--mc-policy", policy, "--mc-mlx-frames", str(frames)]


def build_local_cmd(py, script, target, steps, model_id, controller="input",
                    host=None, port=None, allow_control=False, *, policy="legacy", frames=1):
    """本地游戏命令：argv list，不经 shell。mineflayer 永远不带接管键鼠参数。"""
    cmd = [str(py), str(script), "--target", str(target),
           "--steps", str(steps), "--model", str(model_id)]
    if controller == "mineflayer":
        cmd += mc_control_args(policy, frames)
        cmd += ["--controller", "mineflayer", "--mc-host", str(host),
                "--mc-port", str(port)]
    elif allow_control:
        cmd += ["--allow-control", "--launch", "--wait", "12"]
    return cmd


def build_web_cmd(py, script, target, steps):
    """网页游戏命令：argv list，不经 shell。"""
    return [str(py), str(script), "play", str(target), "--steps", str(steps)]


def build_auto_cmd(py, script, steps):
    """后台自动轮转命令：每回合自动挑一款零依赖网页游戏，argv list 不经 shell。"""
    return [str(py), str(script), "auto", "--steps", str(steps), "--v2-only"]


def mc_planner_args(model_id, policy, planner, goal, goal_count, resume_id, research=True):
    """规划服务地址和凭据由子进程自行读取，不能经 argv 或界面日志转发。"""
    if planner == "off" and resume_id is None:
        return []
    if planner != "qwen":
        raise ValueError("请选择千问规划后再继续任务")
    if policy != "model" or model_id != "mlx:lumine2":
        raise ValueError("千问规划需要选择 Lumine 2 和模型直控")
    if goal not in ("defeat_ender_dragon", "collect_oak"):
        raise ValueError("未知的 Minecraft 总目标")
    if type(goal_count) is not int or not 1 <= goal_count <= 64:
        raise ValueError("橡木原木目标数量需为 1 到 64 的整数")
    if type(research) is not bool:
        raise ValueError("自动查攻略和版本更新必须为布尔值")
    args = ["--mc-planner", planner, "--mc-goal", goal, "--mc-goal-count", str(goal_count)]
    if not research:
        args.append("--mc-no-research")
    if resume_id is not None:
        if not isinstance(resume_id, str) or not re.fullmatch(r"[0-9a-f]{32}", resume_id):
            raise ValueError("无效的 Minecraft 任务编号")
        args.extend(["--mc-resume-id", resume_id])
    return args


def build_mc_auto_cmd(py, script, target, steps, model_id, host="127.0.0.1",
                      port=25565, instruction=MC_AUTO_INSTRUCTION, policy="legacy", frames=1,
                      *, planner="off", goal="defeat_ender_dragon", goal_count=3, resume_id=None,
                      research=True):
    """Minecraft 后台协议控制命令，默认沿用图像规划，显式直控可选千问任务。"""
    control = mc_control_args(policy, frames)
    plan = mc_planner_args(model_id, policy, planner, goal, goal_count, resume_id, research)
    return [str(py), str(script), *control,
            "--target", str(target), "--steps", str(steps), "--model", str(model_id),
            "--controller", "mineflayer", "--mc-host", str(host), "--mc-port", str(port),
            "--mc-username", "AutoPlayBot"] + (plan or ["--instruction", str(instruction)])


def cmd_display(cmd):
    """日志显示命令：list 用 shlex.join；str（仅高级窗口硬编码命令）原样。"""
    return shlex.join([str(x) for x in cmd]) if isinstance(cmd, (list, tuple)) else str(cmd)


def cmd_has(cmd, *tokens):
    """同时兼容 argv list 与旧字符串命令的 flag 判断。"""
    if isinstance(cmd, (list, tuple)):
        return all(str(t) in cmd for t in tokens)
    text = str(cmd)
    return all(str(t) in text for t in tokens)


def selfcheck_text():
    models = run_json(MODELS, "list") or []
    games = run_json(LOCALGAMES, "scan") or []
    cur = next((m for m in models if m["id"] == (run_json(MODELS, "current") or {}).get("id")), None)
    lines = ["=== AutoPlay 运行状态 ===", f"项目根目录: {ROOT}", ""]
    for name, ok in [
        ("自动玩引擎", AUTOPLAY.exists()),
        ("本地游戏驱动", DESKTOP_PLAY.exists()),
        ("node", Path(NODE).exists()),
        ("ego-browser", Path(EGO).exists()),
        ("cli-click", Path(CLICLICK).exists()),
        ("浏览器通道 :3000", port_open(3000)),
        ("游戏服务 :8899", static_ok()),
        ("推理服务 :8909", service_health() is not None),
    ]:
        lines.append(f"  {'✓' if ok else '✗'} {name}")
    lines += ["", f"模型 {len(models)} 个" + (f"，当前：{cur['name']}（{cur['source']}）" if cur else ""),
              f"本地游戏 {len(games)} 个" + ("：" + "、".join(g["name"] for g in games) if games else "（未检测到）")]
    return "\n".join(lines)


# ---------------------------------------------------------------- 主应用
class App:
    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.proc = None
        self.proc_lock = threading.Lock()
        self.current_report = None
        self.mode = "local"          # local | web
        self.local_items = []
        self.web_items = []
        self.selected_local = None
        self.selected_web = None
        self.models = []
        self.model = None
        self._imgs = []
        self._health_busy = False
        self._pending_play = None
        self._run_requested = False   # 已发起运行、后台线程尚未回填 proc 的空窗
        self._games_loaded = False
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.build()
        self._cleanup_orphans()
        # 首帧显示后再扫描，避免开窗卡顿；仍在 Tk 主线程，安全操作控件
        self.root.after(80, self._startup_scan)
        self.poll()
        self.root.after(3000, self._auto_health)

    def _startup_scan(self):
        """延迟到首帧之后的模型/游戏/健康扫描（不挪到后台线程操作 Tk）。"""
        self.reload_models()
        self.reload_games()
        self.refresh_health()

    def _auto_health(self):
        self.refresh_health()
        self.root.after(4000, self._auto_health)

    # ---------- 进程守卫 ----------
    def _orphan_log(self, text):
        """孤儿清理在 build() 之后运行，优先写日志；失败则落 stderr，绝不静默。"""
        try:
            self.term_insert(text, "warn")
        except Exception:
            print(text.strip(), file=sys.stderr)

    def _cleanup_orphans(self):
        cmd_lock = APP_DIR / ".command-pgid"
        if not cmd_lock.exists():
            return
        try:
            raw = cmd_lock.read_text().strip()
        except Exception:
            raw = ""
        finally:
            try:
                cmd_lock.unlink(missing_ok=True)
            except Exception:
                pass
        # 新格式 JSON {"pgid":..,"pid":..}；旧格式纯 int 保持原行为。
        pgid = pid = None
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                pgid, pid = int(data.get("pgid")), int(data.get("pid"))
            else:
                pgid = int(data)
        except Exception:
            return
        if pgid is None:
            return
        if pid is not None:
            # PGID 可能被系统重用：先确认 PID 仍属于记录的进程组，且命令行是本项目脚本，
            # 两项都满足才 killpg；无法确认则跳过，绝不误杀无关进程组。
            try:
                if os.getpgid(pid) != pgid:
                    self._orphan_log(f"[清理] 跳过：pid={pid} 的进程组已变更（记录 pgid={pgid}）\n")
                    return
                out = subprocess.run(["ps", "-p", str(pid), "-o", "command="],
                                     capture_output=True, text=True, timeout=3, env=ENV).stdout or ""
                if not any(tok in out for tok in (str(ROOT),) + KNOWN_SCRIPTS):
                    self._orphan_log(f"[清理] 跳过：pid={pid} 命令行不属于本项目（{out.strip()[:120]}）\n")
                    return
            except Exception as e:
                self._orphan_log(f"[清理] 跳过：无法确认 pid={pid} 归属（{str(e)[:80]}）\n")
                return
        try:
            os.killpg(pgid, 0)
            os.killpg(pgid, signal.SIGTERM)
            self._orphan_log(f"[清理] 已终止上次遗留的进程组 pgid={pgid}\n")
        except (ProcessLookupError, ValueError, FileNotFoundError, PermissionError):
            pass

    def on_close(self):
        with self.proc_lock:
            p = self.proc
        if p and p.poll() is None:
            if not messagebox.askyesno("退出", "自动玩正在进行，退出将终止它。确定吗？"):
                return   # 点「否」：既不终止进程，也不关闭窗口
            try:
                os.killpg(os.getpgid(p.pid), signal.SIGTERM)
            except Exception:
                pass
        self.root.destroy()

    # ---------- UI ----------
    def build(self):
        self.root.title("AutoPlay — 自动玩游戏")
        self.root.geometry("1180x900")
        self.root.minsize(1060, 820)
        self.root.configure(bg=BG)

        st = ttk.Style()
        st.theme_use("clam")
        # 简洁现代：浅灰底 + 白面板/白卡片；层级靠 1px 边框与留白，不靠色块。
        # 字体只保留 20 / 13 / 12 / 11 四档，圆点是图形不算字号。
        st.configure(".", background=BG, foreground=TEXT, font=(FONT, 12), borderwidth=0)
        st.configure("TFrame", background=BG)
        st.configure("Panel.TFrame", background=PANEL)
        st.configure("Card.TFrame", background=PANEL2)
        st.configure("TLabel", background=BG, foreground=TEXT, font=(FONT, 12))
        st.configure("Panel.TLabel", background=PANEL, foreground=TEXT, font=(FONT, 12))
        st.configure("Card.TLabel", background=PANEL2, foreground=TEXT, font=(FONT, 12))
        st.configure("Sub.TLabel", background=PANEL2, foreground=SUB, font=(FONT, 11))
        st.configure("CardSub.TLabel", background=PANEL2, foreground=SUB, font=(FONT, 11))
        st.configure("Hero.TLabel", background=PANEL, foreground=TEXT, font=(FONT, 20, "bold"))
        st.configure("BrandSub.TLabel", background=PANEL, foreground=SUB, font=(FONT, 12))
        # 次级按钮：白底 + 1px 边框，悬停才轻微变化
        st.configure("TButton", background=PANEL2, foreground=TEXT, font=(FONT, 12),
                     padding=(12, 6), borderwidth=1, bordercolor=BORDER)
        st.map("TButton", background=[("active", "#F9FAFB")], foreground=[("active", BLUE)])
        # 主按钮：实心靛蓝白字；禁用退成浅灰，避免「看着能点」
        st.configure("Accent.TButton", background=BLUE, foreground=ON_ACCENT,
                     font=(FONT, 12, "bold"), padding=(14, 8), borderwidth=0)
        st.map("Accent.TButton",
               background=[("active", TEAL), ("disabled", "#E5E7EB")],
               foreground=[("disabled", TS)])
        # 危险按钮：红底白字
        st.configure("Stop.TButton", background=RED, foreground=ON_ACCENT,
                     font=(FONT, 12, "bold"), padding=(10, 6), borderwidth=0)
        st.map("Stop.TButton",
               background=[("active", RED_HI), ("disabled", "#E5E7EB")],
               foreground=[("disabled", TS)])
        # 右上角「高级」：纯文字幽灵按钮
        st.configure("Ghost.TButton", background=PANEL, foreground=SUB,
                     font=(FONT, 11), padding=(8, 4), borderwidth=0)
        st.map("Ghost.TButton", background=[("active", "#F3F4F6")], foreground=[("active", TEXT)])
        st.configure("Card.TCheckbutton", background=PANEL, foreground=TEXT, font=(FONT, 11))
        st.map("Card.TCheckbutton", background=[("active", PANEL)], foreground=[("active", BLUE)])
        # 分段标签：选中用靛蓝极浅底 + 靛蓝字，未选中灰字，克制无重边框
        st.configure("TabOff.TButton", background=PANEL, foreground=SUB,
                     font=(FONT, 12), padding=(14, 6), borderwidth=0)
        st.map("TabOff.TButton", background=[("active", "#F9FAFB")], foreground=[("active", TEXT)])
        st.configure("TabOn.TButton", background="#EEF2FF", foreground=BLUE,
                     font=(FONT, 12, "bold"), padding=(14, 6), borderwidth=0)
        st.configure("TEntry", fieldbackground=FIELD, foreground=TEXT, insertcolor=TEXT,
                     font=(FONT, 12), borderwidth=1, bordercolor=BORDER, relief="flat")
        st.configure("TCombobox", fieldbackground=FIELD, foreground=TEXT, font=(FONT, 12),
                     arrowcolor=SUB, borderwidth=1, bordercolor=BORDER,
                     selectbackground=FIELD, selectforeground=TEXT)
        st.map("TCombobox", fieldbackground=[("readonly", FIELD)],
               foreground=[("readonly", TEXT)], selectbackground=[("readonly", FIELD)],
               selectforeground=[("readonly", TEXT)])
        st.configure("TScrollbar", background="#D1D5DB", troughcolor="#F3F4F6",
                     borderwidth=0, arrowcolor=SUB)
        st.map("TScrollbar", background=[("active", TS)])

        # 顶栏 64px：左主标题 + 灰副标题，右「高级 ▾」幽灵按钮，底部细分隔线
        top = ttk.Frame(self.root, style="Panel.TFrame", height=64)
        top.pack(fill="x", side="top")
        ttk.Label(top, text="AutoPlay", style="Hero.TLabel").pack(side="left", padx=(24, 0))
        ttk.Label(top, text="自动玩游戏", style="BrandSub.TLabel").pack(side="left", padx=(12, 0))
        ModernButton(top, text="高级 ▾", variant="ghost",
                     command=self.toggle_advanced).pack(side="right", padx=20)
        tk.Frame(self.root, bg=DIVIDER, height=1).pack(fill="x", side="top")

        body = ttk.Frame(self.root, style="Panel.TFrame")
        body.pack(fill="both", expand=True, padx=20, pady=(16, 18))

        # ---- 状态 + 模型：白卡左右分区，中间 1px 竖分隔 ----
        card = tk.Frame(body, bg=PANEL2, highlightbackground=BORDER, highlightthickness=1)
        card.pack(fill="x")
        inner = ttk.Frame(card, style="Card.TFrame")
        inner.pack(fill="x", padx=20, pady=18)
        left = ttk.Frame(inner, style="Card.TFrame")
        left.pack(side="left", fill="x", expand=True)
        self.health_dot = tk.Label(left, text="●", fg=SUB, bg=PANEL2, font=(FONT, 14))
        self.health_dot.pack(side="left", padx=(0, 14))
        txt = ttk.Frame(left, style="Card.TFrame")
        txt.pack(side="left", fill="x", expand=True)
        self.health_title = ttk.Label(txt, text="正在检测…", style="Card.TLabel", font=(FONT, 20, "bold"))
        self.health_title.pack(anchor="w")
        self.health_sub = ttk.Label(txt, text="", style="CardSub.TLabel", font=(FONT, 12),
                                    wraplength=460, justify="left")
        self.health_sub.pack(anchor="w", pady=(6, 0))

        right = ttk.Frame(inner, style="Card.TFrame")
        right.pack(side="right")
        tk.Frame(inner, bg=DIVIDER, width=1).pack(side="right", fill="y", padx=(0, 24))
        ttk.Label(right, text="使用的模型", style="CardSub.TLabel",
                  font=(FONT, 11, "bold")).grid(row=0, column=0, sticky="w", pady=(0, 6))
        self.model_box = ttk.Combobox(right, state="readonly", width=46, font=(FONT, 12))
        self.model_box.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        self.model_box.bind("<<ComboboxSelected>>", self._on_model_pick)
        self.model_info = ttk.Label(right, text="", style="CardSub.TLabel", foreground=SUB,
                                    font=(FONT, 11), wraplength=420, justify="left")
        self.model_info.grid(row=2, column=0, sticky="w")
        btns = ttk.Frame(right, style="Card.TFrame")
        btns.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        ModernButton(btns, text="立即检测", variant="secondary",
                     command=self.refresh_health).pack(side="left")
        self.fix_btn = ModernButton(btns, text="启动模型", variant="primary",
                                    command=self.start_service_bg)
        self.fix_btn.pack(side="left", padx=(10, 0))

        # ---- 四项子状态：白底 1px 边框，等宽；语义色只落在圆点与文字 ----
        grid = ttk.Frame(body, style="Panel.TFrame")
        grid.pack(fill="x", pady=(16, 0))
        for i in range(4):
            grid.columnconfigure(i, weight=1, uniform="h")
        self.checks = []
        for i, (key, title) in enumerate([("infer", "推理模型"), ("browser", "浏览器通道"),
                                          ("engine", "本地驱动"), ("static", "游戏服务")]):
            c = tk.Frame(grid, bg=PANEL2, highlightbackground=BORDER, highlightthickness=1)
            c.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 12, 0))
            head = ttk.Frame(c, style="Card.TFrame")
            head.pack(fill="x", padx=16, pady=(14, 0))
            dot = tk.Label(head, text="●", fg=SUB, bg=PANEL2, font=(FONT, 9))
            dot.pack(side="left")
            ttk.Label(head, text=title, style="Card.TLabel",
                      font=(FONT, 11)).pack(side="left", padx=(8, 0))
            val = ttk.Label(c, text="检测中…", style="Card.TLabel", font=(FONT, 13, "bold"),
                            wraplength=210, justify="left")
            val.pack(anchor="w", padx=16, pady=(10, 0))
            hint = ttk.Label(c, text="", style="CardSub.TLabel", font=(FONT, 11),
                             wraplength=210, justify="left")
            hint.pack(anchor="w", padx=16, pady=(4, 14))
            self.checks.append((key, dot, val, hint))

        # ---- 游戏对象选择 ----
        tabs = ttk.Frame(body, style="Panel.TFrame")
        tabs.pack(fill="x", pady=(18, 10))
        self.tab_local = ModernButton(tabs, text="本地游戏", variant="tab_active",
                                      command=lambda: self.switch_mode("local"))
        self.tab_local.pack(side="left")
        self.tab_web = ModernButton(tabs, text="游戏网页", variant="tab_inactive",
                                    command=lambda: self.switch_mode("web"))
        self.tab_web.pack(side="left", padx=(6, 0))
        self.scan_hint = ttk.Label(tabs, text="", style="Panel.TLabel", foreground=SUB, font=(FONT, 11))
        self.scan_hint.pack(side="left", padx=16)
        ModernButton(tabs, text="重新检测", variant="secondary",
                     command=self.reload_games).pack(side="right")
        self.add_btn = ModernButton(tabs, text="添加应用…", variant="secondary",
                                    command=self.add_local_app)
        self.add_btn.pack(side="right", padx=(0, 10))

        self.picker = tk.Frame(body, bg=BG)
        self.picker.pack(fill="x")
        self._col_width = 500   # 本地约 2 列 / 网页约 4 列（switch_mode 同步调整）
        self._cols = 2
        # 只在列数变化时重排；否则 <Configure> 里销毁子控件会再次触发 Configure，
        # 形成无限重建（闪烁 + 高 CPU）。
        self.picker.bind("<Configure>", self._on_picker_configure)

        # ---- 行动区第一行：开始 / 停止 / 步数 / 接管 / 状态 / 清空 ----
        act = ttk.Frame(body, style="Panel.TFrame")
        act.pack(fill="x", pady=(18, 6))
        self.play_btn = ModernButton(act, text="开始自动玩", variant="primary", command=self.start_play)
        self.play_btn.pack(side="left")
        self.stop_btn = ModernButton(act, text="停止", variant="danger",
                                     command=self.stop_command, state="disabled")
        self.stop_btn.pack(side="left", padx=(10, 0))
        ttk.Label(act, text="步数", style="Panel.TLabel", foreground=SUB,
                  font=(FONT, 11)).pack(side="left", padx=(20, 6))
        self.steps_var = tk.StringVar(value="3")
        ttk.Entry(act, textvariable=self.steps_var, width=6).pack(side="left")
        # 默认不接管键鼠：勾选后才允许移动鼠标/按键/启动全屏游戏
        self.control_var = tk.BooleanVar(value=False)
        self.control_check = ttk.Checkbutton(act, text="允许接管键鼠", variable=self.control_var,
                                             style="Card.TCheckbutton")
        self.control_check.pack(side="left", padx=(20, 0))
        self.run_status = ttk.Label(act, text="待机", style="Panel.TLabel", foreground=SUB,
                                    font=(FONT, 11, "bold"))
        self.run_status.pack(side="left", padx=(20, 0))
        ModernButton(act, text="清空日志", variant="secondary",
                     command=lambda: self.term.delete("1.0", "end")).pack(side="right")

        # ---- 行动区第二行：运行方式（限宽）+ MC 地址/端口（仅免占用）+ 提示 ----
        self.mode_row = ttk.Frame(body, style="Panel.TFrame")
        self.mode_row.pack(fill="x", pady=(0, 6))
        ttk.Label(self.mode_row, text="运行方式", style="Panel.TLabel",
                  foreground=SUB, font=(FONT, 11)).pack(side="left", padx=(0, 10))
        self.controller_var = tk.StringVar(value="input")
        self._controller_labels = {
            "input": "原链路（可观察/可授权接管）",
            "mineflayer": "Minecraft 免占用（零键鼠/零桌面）",
        }
        self._controller_display = tk.StringVar(value=self._controller_labels["input"])
        self.controller_box = ttk.Combobox(
            self.mode_row, state="readonly", width=30, font=(FONT, 12),
            textvariable=self._controller_display,
            values=[self._controller_labels["input"], self._controller_labels["mineflayer"]])
        self.controller_box.pack(side="left")
        self.controller_box.bind("<<ComboboxSelected>>", self._on_controller_pick)
        # MC 服地址 / 端口：仅 mineflayer 显示
        self.mc_fields = ttk.Frame(self.mode_row, style="Panel.TFrame")
        ttk.Label(self.mc_fields, text="MC 服地址", style="Panel.TLabel",
                  foreground=SUB, font=(FONT, 11)).pack(side="left", padx=(18, 6))
        self.mc_host_var = tk.StringVar(value="127.0.0.1")
        ttk.Entry(self.mc_fields, textvariable=self.mc_host_var, width=18).pack(side="left")
        ttk.Label(self.mc_fields, text="端口", style="Panel.TLabel",
                  foreground=SUB, font=(FONT, 11)).pack(side="left", padx=(16, 6))
        self.mc_port_var = tk.StringVar(value="25565")
        ttk.Entry(self.mc_fields, textvariable=self.mc_port_var, width=8).pack(side="left")
        # 弱提示：11px 灰字、限宽换行，默认安静；免占用时由 _on_controller_pick 变黄
        self.scope_hint = ttk.Label(self.mode_row, text="默认只观察，不动键鼠；勾选左侧才允许接管",
                                    style="Panel.TLabel", foreground=SUB, font=(FONT, 11),
                                    wraplength=320, justify="left")
        self.scope_hint.pack(side="right")
        self._on_controller_pick()   # 初始化显示/提示（默认 input）

        # ---- 日志 ----
        log_head = ttk.Frame(body, style="Panel.TFrame")
        log_head.pack(fill="x", pady=(10, 6))
        ttk.Label(log_head, text="运行日志", style="Panel.TLabel", foreground=TEAL,
                  font=(FONT, 13, "bold")).pack(side="left")
        tk.Frame(log_head, bg=DIVIDER, height=1).pack(side="left", fill="x", expand=True,
                                                      padx=(12, 0))
        log_box = ttk.Frame(body, style="Panel.TFrame")
        log_box.pack(fill="both", expand=True)
        self.term = tk.Text(log_box, wrap="word", bg=TERM_BG, fg=TEXT, font=(MONO, 11),
                            insertbackground=TEXT, relief="flat", padx=12, pady=10, height=10,
                            highlightthickness=1, highlightbackground=BORDER)
        self.term.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(log_box, orient="vertical", command=self.term.yview)
        sb.pack(side="right", fill="y")
        self.term.configure(yscrollcommand=sb.set)
        for tag, color in [("cmd", BLUE), ("ok", GREEN), ("err", RED), ("warn", YELLOW),
                           ("info", SUB), ("out", TEXT), ("ts", TS)]:
            self.term.tag_configure(tag, foreground=color)
        self.term.tag_raise("ts")   # 时间戳覆盖在正文语义色之上，但只作用于时间戳那段字符

    # ---------- 运行方式 ----------
    def _on_controller_pick(self, _evt=None):
        """切换运行方式：mineflayer 显示 MC 服地址/端口、禁用键鼠接管并改提示。"""
        label = self._controller_display.get()
        choice = next((k for k, v in self._controller_labels.items() if v == label), "input")
        self.controller_var.set(choice)
        if choice == "mineflayer":
            self.mc_fields.pack(side="left")
            self.control_var.set(False)
            self.control_check.config(state="disabled")
            # 用户主动选择时才探测；build() 里的初始化调用不做同步子进程扫描
            pre = run_json(MC_CONTROLLER, "probe") if _evt is not None else None
            if pre is not None:
                self._mc_probe = pre
            known = pre if pre is not None else (getattr(self, "_mc_probe", None) or {})
            ready = bool(known.get("offscreenReady"))
            visual = "优先离屏 3D，按游戏版本选择" if ready else "优先体素简图，失败后使用状态图"
            self.scope_hint.config(
                text=f"免占用：不截屏、不动键鼠、不占桌面；视觉：{visual}",
                foreground=YELLOW)
            if _evt is not None and not ready and hasattr(self, "term"):
                self.term_insert(f"[视觉] 当前视觉：{visual}\n", "warn")
        else:
            self.mc_fields.pack_forget()
            self.control_check.config(state="normal")
            self.scope_hint.config(
                text="默认只观察，不动键鼠；勾选左侧才允许接管",
                foreground=SUB)
        self._refresh_controls()

    # ---------- 按钮状态 ----------
    def _refresh_controls(self):
        """统一同步开始/停止按钮：运行中禁止重复开始；纯文本模型不能玩本地游戏。"""
        if not hasattr(self, "play_btn"):
            return
        running = bool(getattr(self, "_run_requested", False))
        if not running:
            with self.proc_lock:
                running = bool(self.proc and self.proc.poll() is None)
        pending = bool(getattr(self, "_pending_play", None))
        if running or pending:
            self.play_btn.config(state="disabled")
            self.stop_btn.config(state="normal" if running else "disabled")
            return
        self.stop_btn.config(state="disabled")
        blind = bool(self.model and self.model.get("drive") == "none")
        # 免占用模式目前只支持 Minecraft：非 MC 对象直接禁用开始键，避免点了才报错
        wrong_kind = False
        if (self.mode == "local" and getattr(self, "controller_var", None)
                and self.controller_var.get() == "mineflayer"):
            wrong_kind = bool(self.selected_local and self.selected_local.get("kind") != "minecraft")
        self.play_btn.config(
            state="disabled" if (self.mode == "local" and (blind or wrong_kind)) else "normal")

    # ---------- 模型 ----------
    def reload_models(self):
        self.models = run_json(MODELS, "list") or []
        cur = run_json(MODELS, "current") or {}
        self.model = next((m for m in self.models if m["id"] == cur.get("id")), None) or (self.models[0] if self.models else None)
        labels = [self._model_label(m) for m in self.models]
        self.model_box.configure(values=labels)
        if self.model:
            self.model_box.set(self._model_label(self.model))
        self._apply_model_info()

    @staticmethod
    def _model_label(m):
        drive = {"native": "原生动作", "intent": "视觉意图", "none": "纯文本"}[m["drive"]]
        bits = [m["source"], m["params"]]
        if m.get("sizeGB"):
            bits.append(f"{m['sizeGB']}GB")
        bits.append(drive)
        if not m.get("ready", True):
            bits.append("权重缺失")
        return f"{m['name']} ｜ " + " · ".join(bits)

    def _apply_model_info(self):
        m = self.model
        if not m:
            self.model_info.config(text="没有可用模型 · 请先添加模型", foreground=RED)
            return
        bits = [m["source"], m["params"]]
        if m.get("sizeGB"):
            bits.append(f"{m['sizeGB']}GB")
        bits.append({"native": "能直接出动作", "intent": "看画面给意图", "none": "不能看图"}[m["drive"]])
        if not m.get("ready", True) and m.get("note"):
            bits.append(m["note"])
        color = GREEN if (m["drive"] != "none" and m.get("ready", True)) else YELLOW
        self.model_info.config(text=" · ".join(bits), foreground=color)
        self._refresh_controls()

    def _on_model_pick(self, _evt=None):
        idx = self.model_box.current()
        if idx < 0 or idx >= len(self.models):
            return
        m = self.models[idx]
        run_json(MODELS, "set", m["id"])
        self.model = m
        self._apply_model_info()
        self.term_insert(f"[模型] 已切换到 {m['name']}（{m['source']}）\n", "cmd")
        if m["drive"] == "none":
            self.term_insert("[模型] 该模型不能看图，无法参与游戏决策\n", "warn")
        self.refresh_health()

    # ---------- 游戏列表 ----------
    def reload_games(self):
        self.local_items = run_json(LOCALGAMES, "scan") or []
        self.web_items = run_json(WEBGAMES, "list") or []
        if self.selected_local is None or not any(g["id"] == self.selected_local["id"] for g in self.local_items):
            self.selected_local = self.local_items[0] if self.local_items else None
        if self.selected_web is None or not any(g["id"] == self.selected_web["id"] for g in self.web_items):
            self.selected_web = self.web_items[0] if self.web_items else None
        self._layout_cards(force=True)
        self._update_hint()
        if getattr(self, "_games_loaded", False) and hasattr(self, "term"):
            self.term_insert(
                f"[检测] 已更新：本地游戏 {len(self.local_items)} 款 · 游戏网页 {len(self.web_items)} 个\n", "info")
        self._games_loaded = True

    def switch_mode(self, mode):
        self.mode = mode
        self.tab_local.config(style="TabOn.TButton" if mode == "local" else "TabOff.TButton")
        self.tab_web.config(style="TabOn.TButton" if mode == "web" else "TabOff.TButton")
        self.add_btn.config(text="添加应用…" if mode == "local" else "添加网址…",
                            command=self.add_local_app if mode == "local" else self.add_web_url)
        # 运行方式行只在本地游戏分区显示，网页分区隐藏
        if hasattr(self, "mode_row"):
            if mode == "web":
                self.mode_row.pack_forget()
            else:
                self.mode_row.pack(fill="x", pady=(0, 6))
        # 本地游戏卡片更宽（2 列），网页 4 列；同步列宽阈值与当前列数，
        # 让 <Configure> 不会立刻把它们改回去（防死循环逻辑保持不变）。
        self._col_width = 280 if mode == "web" else 500
        self._cols = 4 if mode == "web" else 2
        self._layout_cards(force=True)
        self._update_hint()
        self._refresh_controls()
        self.refresh_health()

    def _current_items(self):
        return self.local_items if self.mode == "local" else self.web_items

    def _update_hint(self):
        items = self._current_items()
        if self.mode == "local":
            sel = " · 已选中，可开始" if self.selected_local else " · 点卡片选择"
            self.scan_hint.config(text=f"已检测到 {len(items)} 款{sel}")
        else:
            sel = " · 已选中，可开始" if self.selected_web else " · 点卡片选择"
            self.scan_hint.config(text=f"{len(items)} 个游戏网页{sel}")

    def _on_picker_configure(self, event):
        # 防死循环核心不变：只在算出的列数真的变化时重排。
        # _col_width 随模式切换（本地约 500 → 2 列，网页约 280 → 4 列）。
        cols = max(1, min(6, event.width // getattr(self, "_col_width", 240)))
        if cols != self._cols:
            self._cols = cols
            self._layout_cards(force=True)

    def _layout_cards(self, force=False):
        for w in self.picker.winfo_children():
            w.destroy()
        self._imgs.clear()
        items = list(self._current_items())
        cols = getattr(self, "_cols", 4) or 4
        for i in range(cols):
            self.picker.columnconfigure(i, weight=1, uniform="c")
        for idx, it in enumerate(items):
            sel = ((self.mode == "local" and self.selected_local and it["id"] == self.selected_local["id"])
                   or (self.mode == "web" and self.selected_web and it["id"] == self.selected_web["id"]))
            self._make_card(self.picker, it, idx // cols, idx % cols, sel)
        if not items:
            tip = ("未检测到已安装的游戏。点右上「添加应用…」手动选一个 .app。"
                   if self.mode == "local" else "暂无游戏网页。点右上「添加网址…」添加网址后即可开始。")
            glyph = "🎮" if self.mode == "local" else "🌐"
            empty = tk.Label(self.picker, text=f"{glyph}   {tip}", bg=BG, fg=SUB,
                             font=(FONT, 12), anchor="w", justify="left", padx=16, pady=14)
            empty.grid(row=0, column=0, columnspan=cols, sticky="ew", pady=(4, 0))

    def _make_card(self, parent, it, row, col, selected):
        # 选中/未选中都是白底，只靠边框 + 左上角竖条 + 右上角「已选」区分层次。
        bg = PANEL2
        border = BLUE if selected else BORDER
        f = tk.Frame(parent, bg=bg,
                     highlightbackground=border, highlightthickness=2 if selected else 1)
        f.grid(row=row, column=col, sticky="nsew", padx=(0 if col == 0 else 12, 0), pady=(0, 12))
        if selected:
            # 左上角细靛蓝竖条（place 不参与 pack 布局，不挤压内容）
            tk.Frame(f, bg=BLUE, width=3).place(x=0, y=0, relheight=1.0)
        # 图标区固定尺寸：本地真实图标 40px；网页 emoji 落在浅灰小方块里。
        icon_side = 44 if self.mode == "local" else 40
        icon_bg = BG if self.mode == "web" else bg
        icon_box = tk.Frame(f, bg=icon_bg, width=icon_side, height=icon_side)
        icon_box.pack(side="left", padx=(14, 12), pady=14)
        icon_box.pack_propagate(False)
        icon = it.get("icon")
        showed = False
        if icon and Path(icon).exists():
            try:
                img = tk.PhotoImage(file=icon)
                scale = max(1, (max(img.width(), img.height()) + 39) // 40)
                if scale > 1:
                    img = img.subsample(scale, scale)
                self._imgs.append(img)   # 保持引用，防止被 GC 后图标消失
                tk.Label(icon_box, image=img, bg=icon_bg).pack(expand=True)
                showed = True
            except Exception:
                showed = False
        if not showed:
            fallback = "🌐" if self.mode == "web" else "🎮"
            if icon and not ("/" in str(icon) or "\\" in str(icon)):
                fallback = icon  # 网页游戏的 emoji 图标
            tk.Label(icon_box, text=fallback, bg=icon_bg, fg=TEXT,
                     font=(FONT, 22)).pack(expand=True)
        info = tk.Frame(f, bg=bg)
        info.pack(side="left", fill="x", expand=True, pady=(16, 0))
        tk.Label(info, text=it["name"], bg=bg, fg=TEXT,
                 font=(FONT, 12, "bold"), anchor="w", wraplength=380,
                 justify="left").pack(fill="x")
        tk.Label(info, text=f"{it.get('source','')} · {it.get('note','')}"[:40], bg=bg, fg=SUB,
                 font=(FONT, 11), anchor="w", wraplength=380,
                 justify="left").pack(fill="x", pady=(5, 0))
        if selected:
            # 右上角小灰字「已选」，替代大号绿色 ✓ 已选中；未选中不占位，避免拥挤。
            tk.Label(f, text="已选", bg=bg, fg=SUB,
                     font=(FONT, 11)).place(relx=1.0, x=-14, y=12, anchor="ne")
        self._bind_click(f, lambda: self._select(it))

    def _bind_click(self, w, fn):
        w.bind("<Button-1>", lambda e: fn())
        for c in w.winfo_children():
            self._bind_click(c, fn)

    def _select(self, it):
        if self.mode == "local":
            self.selected_local = it
        else:
            self.selected_web = it
        self.steps_var.set(str(it.get("steps", 3)))
        self._layout_cards(force=True)
        kind = "本地游戏" if self.mode == "local" else "网页游戏"
        self.term_insert(f"[选择] {kind}：{it['name']}（{it.get('source','')}）\n", "info")
        self._refresh_controls()

    # ---------- 添加 ----------
    def add_local_app(self):
        p = filedialog.askopenfilename(title="选择游戏应用", initialdir="/Applications",
                                       filetypes=[("应用", "*.app"), ("全部", "*")])
        if not p:
            p = filedialog.askdirectory(title="选择游戏所在目录", initialdir="/Applications")
            if not p:
                return
        run_json(LOCALGAMES, "add", p)
        self.reload_games()
        self.term_insert(f"[本地游戏] 已添加 {p}\n", "ok")

    def add_web_url(self):
        win = tk.Toplevel(self.root)
        win.title("添加游戏网页")
        win.geometry("520x170")
        win.configure(bg=PANEL)
        ttk.Label(win, text="游戏网址", style="Panel.TLabel", foreground=SUB).pack(anchor="w", padx=16, pady=(16, 4))
        url_var = tk.StringVar()
        ttk.Entry(win, textvariable=url_var, width=64).pack(fill="x", padx=16)
        ttk.Label(win, text="名称（可留空）", style="Panel.TLabel", foreground=SUB).pack(anchor="w", padx=16, pady=(10, 4))
        name_var = tk.StringVar()
        ttk.Entry(win, textvariable=name_var, width=32).pack(fill="x", padx=16)

        def ok():
            url = url_var.get().strip()
            if not url:
                messagebox.showwarning("缺少网址", "请填入网址")
                return
            run_json(WEBGAMES, "add", url, *( [name_var.get().strip()] if name_var.get().strip() else [] ))
            win.destroy()
            self.reload_games()
            self.term_insert(f"[网页游戏] 已添加 {url}\n", "ok")

        ModernButton(win, text="添加", variant="primary",
                     command=ok).pack(anchor="e", padx=16, pady=10)

    # ---------- 运行状态 ----------
    def refresh_health(self, model=None):
        if self._health_busy:
            return
        self._health_busy = True
        # 捕获快照：探测在后台线程里进行，期间用户可能切换模型；
        # 用发起时的模型算状态，回填时才不会与当前选中模型错配。
        snapshot = model or self.model
        threading.Thread(target=self._probe_health, args=(snapshot,), daemon=True).start()

    def _probe_health(self, model=None):
        mid = (model or {}).get("id") if isinstance(model, dict) else None
        try:
            m = model
            h = service_health()
            tags = ollama_tags()
            model_ok = False
            if m and m["kind"] == "mlx":
                model_ok = bool(h and h.get("loaded"))
            elif m and m["kind"] == "ollama":
                names = [x.get("name") for x in (tags or [])]
                model_ok = m["name"] in names
            state = {
                "infer": h, "browser": os.access(EGO, os.X_OK), "static": static_ok(),
                "engine": DESKTOP_PLAY.exists() and AUTOPLAY.exists()
                          and Path(NODE).exists() and Path(CLICLICK).exists(),
                "model_ok": model_ok, "ollama": tags is not None,
                "model_id": mid,
            }
        except Exception:
            state = {"infer": None, "browser": False, "static": False, "engine": False,
                     "model_ok": False, "ollama": False, "model_id": mid}
        self.q.put(("health", state))

    def _apply_health(self, s):
        # 优先用探测快照里的 model_id 找回当时的模型；找不到再退回当前选中模型，
        # 避免探测飞行中切模型导致状态与显示错配。
        mid = s.get("model_id")
        m = next((x for x in self.models if x.get("id") == mid), None) if mid else None
        if m is None:
            m = self.model
        mlx_loaded = bool(s.get("infer") and s["infer"].get("loaded"))
        ollama_online = bool(s.get("ollama"))
        is_mlx = bool(m and m["kind"] == "mlx")
        is_ollama = bool(m and m["kind"] == "ollama")
        blind = bool(m and m.get("drive") == "none")
        ok = {
            "infer": bool(s.get("model_ok")) if is_ollama else mlx_loaded,
            "browser": bool(s.get("browser")),
            "engine": bool(s.get("engine")),
            "static": bool(s.get("static")),
        }
        if blind:
            ok["infer"] = False

        if blind:
            texts = {"infer": "不能看图"}
        elif not m:
            texts = {"infer": "未选择模型"}
        elif is_mlx:
            texts = {"infer": "已加载" if mlx_loaded else "未启动"}
        else:
            texts = {"infer": ("在线" if ok["infer"] else
                               ("Ollama 无此模型" if ollama_online else "Ollama 未运行"))}
        texts["browser"] = "Ego Lite 已安装" if ok["browser"] else "未连接"
        texts["engine"] = "就绪" if ok["engine"] else "缺少依赖"
        texts["static"] = "在线 · 8899" if ok["static"] else "按需自动启动"

        if blind:
            h_infer = "换成带视觉的模型；游戏网页不受影响"
        elif not m:
            h_infer = "在上方下拉框选择一个模型"
        elif is_mlx and not mlx_loaded:
            h_infer = "点「启动模型」加载权重"
        elif is_ollama and not ok["infer"]:
            h_infer = "检查 Ollama 是否运行、是否已装该模型"
        else:
            h_infer = "模型已就绪"
        hints = {
            "infer": h_infer,
            "browser": "游戏网页需要它，请检查浏览器通道" if not ok["browser"] else "游戏网页通道正常",
            "engine": "缺少 node / cliclick 等依赖" if not ok["engine"] else "本地游戏可正常驱动",
            "static": "打开内置游戏网页时会自动启动" if not ok["static"] else "内置游戏网页可玩",
        }
        optional = {"static"}
        for key, dot, val, hint in self.checks:
            good = ok[key] or key in optional
            dot.config(fg=GREEN if ok[key] else (YELLOW if key in optional else RED))
            val.config(text=texts[key], foreground=(GREEN if ok[key] else SUB) if good else RED)
            hint.config(text=hints[key], foreground=SUB if good else YELLOW)

        if self.mode == "web" and not ok["browser"]:
            title, color = "游戏网页不可用 · 通道未连接", RED
            sub = "请检查浏览器通道后重试；本地游戏不受影响"
        elif self.mode == "web" and ok["browser"] and (blind or not m):
            # 网页游戏用浏览器内部事件，不依赖当前模型；纯文本/未选模型不应把主状态
            # 降级成「模型不可用」。四项子状态仍如实显示推理模型的能力。
            title, color = "运行正常", GREEN
            sub = "网页游戏不依赖当前模型；浏览器通道已连接，可以开始自动玩"
        elif not m:
            title, color = "未选择模型", YELLOW
            sub = "请在上方模型下拉框中选择一个可用模型"
        elif blind:
            title, color = "模型不可用 · 不能看图", YELLOW
            sub = "当前模型是纯文本模型，玩不了本地游戏；换成带视觉的模型即可（游戏网页不受影响）"
        elif ok["engine"] and ok["infer"]:
            title, color = "运行正常", GREEN
            sub = f"{m['name']} 已就绪，可以开始自动玩"
        elif ok["engine"]:
            title, color = "可运行 · 模型未就绪", YELLOW
            if is_mlx:
                sub = "点「启动模型」加载权重后即可开始；也可直接点开始自动启动"
            elif is_ollama and not ollama_online:
                sub = "Ollama 未运行，请启动后重试"
            else:
                sub = "所选模型不可用，换一个模型或检查 Ollama"
        else:
            title, color = "环境异常", RED
            sub = "缺少本地游戏依赖（node / cliclick）；游戏网页仍可尝试"
        self.health_dot.config(fg=color)
        self.health_title.config(text=title, foreground=color)
        self.health_sub.config(text=sub)

        need_mlx = (is_mlx and not mlx_loaded)
        if need_mlx:
            self.fix_btn.config(state="normal", text="启动模型")
            self.fix_btn.pack(side="left", padx=(6, 0))
        else:
            self.fix_btn.pack_forget()
        if hasattr(self, "service_info"):
            self.service_info.config(
                text=f"运行中 · {json.dumps(s['infer'], ensure_ascii=False)}" if mlx_loaded
                else "未启动（MLX 模型需要；Ollama 模型不需要）")
        self._refresh_controls()

    def start_service_bg(self):
        h = service_health()   # 单次快照：避免两次调用结果抖动导致崩溃/误判
        if h and h.get("loaded"):
            if getattr(self, "_pending_play", None):
                # 与 start_play 的竞态：那边刚判定未就绪设了 pending，这边已就绪，
                # 直接入队让 poll 消费，否则 pending 会永久滞留。
                self.q.put(("pending", True))
            else:
                self.refresh_health()
            return
        self.fix_btn.config(state="disabled", text="启动中…")
        threading.Thread(target=self._start_service_worker, daemon=True).start()

    def _start_service_worker(self):
        log = ROOT / "minecraft/runs/app-service.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        lf = open(log, "ab")
        model_name = Path((self.model or {}).get("path") or str(ROOT / "lumine2")).name
        try:
            cmd = mlx_service_cmd(self.model)
            p = subprocess.Popen(cmd, cwd=str(ROOT / "lumine2"), stdout=lf, stderr=subprocess.STDOUT,
                                 env=ENV, start_new_session=True)
            STATE_FILE.write_text(json.dumps({"pid": p.pid}, indent=2))
            self.q.put(("out", f"[模型] 启动 pid={p.pid} · {model_name}\n"))
            ok = False
            exited = False
            for _ in range(360):  # 19GB 权重预加载可能需数分钟
                if p.poll() is not None:
                    exited = True
                    break
                h = service_health()
                if h and h.get("loaded"):
                    ok = True
                    break
                time.sleep(0.5)
            msg = "[模型] ✓ 已就绪\n" if ok else (
                "[模型] ✗ 启动进程已退出（见 app-service.log）\n" if exited
                else "[模型] ✗ 加载超时（180s），详见 app-service.log\n")
            self.q.put(("out", msg))
            if getattr(self, "_pending_play", None):
                self.q.put(("pending", ok))
        except Exception as e:
            self.q.put(("out", f"[模型] ✗ {e}\n"))
            if self._pending_play:
                self.q.put(("pending", False))
        finally:
            try:
                lf.close()
            except Exception:
                pass
            self.q.put(("refresh", None))

    def stop_service(self):
        pid = None
        if STATE_FILE.exists():
            try:
                pid = json.loads(STATE_FILE.read_text()).get("pid")
            except Exception:
                pass
        if not pid:
            messagebox.showinfo("服务", "没有本程序启动的服务记录。")
            return
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
            self.term_insert(f"[服务] 已停止 pid={pid}\n", "warn")
            STATE_FILE.unlink(missing_ok=True)
        except Exception as e:
            self.term_insert(f"[服务] 停止失败: {e}\n", "err")
        self.refresh_health()

    # ---------- 开始 ----------
    def start_play(self):
        with self.proc_lock:
            if self.proc and self.proc.poll() is None:
                messagebox.showwarning("忙碌", "已有任务在进行，请先停止或等待完成。")
                return
        steps_raw = self.steps_var.get().strip()
        try:
            steps = int(steps_raw)
        except ValueError:
            messagebox.showwarning("步数无效", "步数需填 1-100 的整数，当前值无效，请重新输入。")
            return
        if not (1 <= steps <= 100):
            messagebox.showwarning("步数超出范围", "步数需在 1-100 之间，请重新输入。")
            return

        if self.mode == "local":
            it = self.selected_local
            if not it:
                messagebox.showwarning("未选择", "先选一款本地游戏，或点「添加应用…」。")
                return
            if not self.model or self.model["drive"] == "none":
                messagebox.showwarning("模型不支持", "当前模型不能看图，请换一个视觉模型。")
                return
            self.term_insert(f"\n=== 本地游戏：{it['name']} · {steps} 步 · {self.model['name']} ===\n", "cmd")
            controller = self.controller_var.get()
            if controller == "mineflayer":
                # 免占用链路目前只覆盖 Minecraft 协议型对象
                if it.get("kind") != "minecraft":
                    messagebox.showwarning(
                        "不支持", "免占用模式目前只支持 Minecraft；请选 Minecraft 或切回原链路。")
                    return
                try:
                    port = int(self.mc_port_var.get().strip())
                except ValueError:
                    port = 0
                if not (1 <= port <= 65535):
                    messagebox.showwarning("端口无效", "MC 端口需填 1-65535 的整数，请重新输入。")
                    return
                host = self.mc_host_var.get().strip() or "127.0.0.1"
                if not valid_mc_host(host):
                    messagebox.showwarning(
                        "MC 地址无效", "MC 服地址只允许字母、数字、点、连字符和冒号（IPv6）；"
                                     "不能包含空格、引号或斜杠。")
                    return
                pre = run_json(MC_CONTROLLER, "probe")
                self._mc_probe = pre
                if not pre or not pre.get("ok"):
                    hint = (pre or {}).get("hint") or (
                        "状态示意图模式只需 Node + mineflayer：\n"
                        f"cd {ROOT / 'minecraft' / 'mineflayer-bridge'} && npm install mineflayer")
                    messagebox.showwarning("缺少依赖", f"Minecraft 免占用链路依赖不可用：\n{hint}")
                    return
                if not pre.get("offscreenReady"):
                    self.term_insert("[视觉] 优先使用第一人称体素简图，失败后使用状态图。\n", "warn")
                if self.control_var.get():
                    self.term_insert("[安全] 免占用模式忽略接管键鼠\n", "warn")
                    self.control_var.set(False)
                cmd = build_local_cmd(PY, DESKTOP_PLAY, it["id"], steps, self.model["id"],
                                      controller="mineflayer", host=host, port=port)
                self.term_insert("[安全] 免占用模式：不截屏、不动键鼠、不启动客户端、不占桌面\n", "warn")
                self.term_insert(f"[命令] {cmd_display(cmd)}\n", "info")
                self.run_status.config(text="正在连接 MC 服…", foreground=YELLOW)
            else:
                # 原链路：默认观察，勾选才追加接管参数（行为不变）
                control = bool(self.control_var.get())
                cmd = build_local_cmd(PY, DESKTOP_PLAY, it["id"], steps, self.model["id"],
                                      allow_control=control)
                if control:
                    self.term_insert("[安全] 已允许接管键鼠：会移动鼠标、按键，并启动游戏\n", "warn")
                    self.root.iconify()
                else:
                    self.term_insert("[安全] 观察模式：只判读画面，不移动鼠标、不按键、不启动游戏\n", "warn")
                self.term_insert(f"[命令] {cmd_display(cmd)}\n", "info")
                self.run_status.config(text="正在启动游戏…" if control else "正在观察…", foreground=YELLOW)
            # MLX 模型要先有推理服务；没就绪就自动拉起，拉起后接着跑（两种 controller 都需要）
            if self.model["kind"] == "mlx":
                h = service_health()
                if not (h and h.get("loaded")):
                    self._pending_play = (cmd, it["name"])
                    self.term_insert("[模型] 推理服务未就绪，先自动启动…\n", "warn")
                    self.run_status.config(text="正在启动模型…", foreground=YELLOW)
                    self._refresh_controls()
                    self.start_service_bg()
                    return
        else:
            it = self.selected_web
            if not it:
                messagebox.showwarning("未选择", "先选一个网页游戏。")
                return
            self.term_insert(f"\n=== 网页游戏：{it['name']} · {steps} 步 ===\n", "cmd")
            cmd = build_web_cmd(PY, AUTOPLAY, it["id"], steps)
            self.term_insert(f"[命令] {cmd_display(cmd)}\n", "info")
            self.run_status.config(text="正在自动玩…", foreground=YELLOW)
        self._run_bg(cmd, str(APP_DIR), it["name"])
        self._refresh_controls()

    def toggle_advanced(self):
        if getattr(self, "_adv_win", None) and self._adv_win.winfo_exists():
            self._adv_win.lift()
            return
        win = tk.Toplevel(self.root)
        win.title("研发工具（内部使用）")
        win.geometry("980x520")
        win.configure(bg=PANEL)
        self._adv_win = win
        svc = ttk.Frame(win, style="Card.TFrame")
        svc.pack(fill="x", padx=12, pady=12)
        ttk.Label(svc, text="推理服务（MLX）", style="Card.TLabel", font=(FONT, 12, "bold")).pack(anchor="w", padx=12, pady=(10, 4))
        self.service_info = ttk.Label(svc, text="", style="CardSub.TLabel", wraplength=900)
        self.service_info.pack(anchor="w", padx=12)
        r = ttk.Frame(svc, style="Card.TFrame")
        r.pack(fill="x", padx=12, pady=(6, 12))
        ModernButton(r, text="启动", variant="primary",
                     command=self.start_service_bg).pack(side="left", padx=(0, 6))
        ModernButton(r, text="停止", variant="danger",
                     command=self.stop_service).pack(side="left")
        cmds = ttk.Frame(win, style="Panel.TFrame")
        cmds.pack(fill="both", expand=True, padx=12)
        for group, items in ADVANCED.items():
            gf = ttk.Frame(cmds, style="Panel.TFrame")
            gf.pack(fill="x", pady=6)
            ttk.Label(gf, text=group, style="Panel.TLabel", foreground=SUB, font=(FONT, 11, "bold")).pack(side="left", padx=(2, 8))
            for name, cmd, cwd in items:
                ModernButton(gf, text=name, variant="secondary",
                             command=lambda c=cmd, d=cwd, n=name: (win.withdraw(), self.run_command(c, d, n))).pack(side="left", padx=2)
        rf = ttk.Frame(win, style="Panel.TFrame")
        rf.pack(fill="x", padx=12, pady=12)
        ttk.Label(rf, text="报告", style="Panel.TLabel", foreground=SUB, font=(FONT, 11, "bold")).pack(side="left", padx=(2, 8))
        for label, path in REPORTS:
            ModernButton(rf, text=label, variant="secondary",
                         command=lambda p=path: self.open_report(p)).pack(side="left", padx=2)
        self.refresh_health()

    def open_report(self, path):
        if path.exists():
            subprocess.run(["open", str(path)], env=ENV)
        else:
            messagebox.showwarning("报告", f"文件不存在: {path}")

    # ---------- 后台执行 ----------
    def _run_bg(self, cmd, cwd, name):
        self._run_requested = True
        threading.Thread(target=self._worker, args=(cmd, cwd), daemon=True).start()

    def _worker(self, cmd, cwd):
        try:
            # argv list 一律 shell=False（GUI 生成，杜绝注入）；str 仅高级窗口硬编码命令保留 shell=True
            shell = isinstance(cmd, str)
            p = subprocess.Popen(cmd, shell=shell, cwd=cwd, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, bufsize=1, env=ENV,
                                 start_new_session=True)
            with self.proc_lock:
                self.proc = p
            cmd_lock = APP_DIR / ".command-pgid"
            try:
                # 记录 PID + PGID，供下次启动时校验归属，防止 PGID 被系统重用后误杀。
                cmd_lock.write_text(json.dumps({"pgid": os.getpgid(p.pid), "pid": p.pid}))
            except Exception:
                pass
            for line in p.stdout:
                self.q.put(("out", line))
            rc = p.wait()
            cmd_lock.unlink(missing_ok=True)
            self.q.put(("rc", rc))
        except Exception as e:
            (APP_DIR / ".command-pgid").unlink(missing_ok=True)
            self.q.put(("out", f"[异常] {e}\n"))
            self.q.put(("rc", -1))

    def run_command(self, cmd, cwd, name):
        with self.proc_lock:
            if self.proc and self.proc.poll() is None:
                messagebox.showwarning("忙碌", "已有任务在执行。")
                return
        self.term_insert(f"\n$ {cmd_display(cmd)}\n", "cmd")
        self.run_status.config(text="运行中…", foreground=YELLOW)
        self._run_bg(cmd, cwd, name)
        self._refresh_controls()

    def stop_command(self):
        with self.proc_lock:
            p = self.proc
        if p and p.poll() is None:
            try:
                os.killpg(os.getpgid(p.pid), signal.SIGTERM)
                self.term_insert("[停止] 已发送 SIGTERM\n", "warn")
            except Exception as e:
                self.term_insert(f"[停止] 失败: {e}\n", "err")

    def poll(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "out":
                    self.term_insert(val, self._classify(val))
                elif kind == "rc":
                    ok = val == 0
                    self.term_insert(f"\n[完成] 退出码 {val}\n", "ok" if ok else "err")
                    self.run_status.config(text=f"上次{'成功' if ok else '失败'} · {time.strftime('%H:%M')}",
                                           foreground=GREEN if ok else RED)
                    self._run_requested = False
                    with self.proc_lock:
                        self.proc = None
                    self._refresh_controls()
                    try:
                        self.root.deiconify()
                    except Exception:
                        pass
                    self.refresh_health()
                elif kind == "refresh":
                    self.refresh_health()
                elif kind == "health":
                    self._health_busy = False
                    self._apply_health(val)
                elif kind == "pending":
                    pending, self._pending_play = getattr(self, "_pending_play", None), None
                    if not pending:
                        continue
                    cmd, name = pending
                    if val:
                        self.term_insert("[模型] 就绪，继续\n", "ok")
                        if cmd_has(cmd, "--controller", "mineflayer"):
                            # 免占用链路不最小化窗口、不接管键鼠
                            self.run_status.config(text="正在连接 MC 服…", foreground=YELLOW)
                        else:
                            if cmd_has(cmd, "--allow-control"):
                                self.root.iconify()
                            self.run_status.config(
                                text="正在启动游戏…" if cmd_has(cmd, "--allow-control") else "正在观察…",
                                foreground=YELLOW)
                        self._run_bg(cmd, str(APP_DIR), name)
                        self._refresh_controls()
                    else:
                        self._refresh_controls()
                        self.run_status.config(text="模型未就绪", foreground=RED)
                        messagebox.showwarning("模型未就绪", "推理服务启动失败，详见运行日志。")
        except queue.Empty:
            pass
        self.root.after(80, self.poll)

    @staticmethod
    def _classify(line):
        # SUMMARY 行的颜色以内容为准：无窗口 / 判读全失败时不能标成绿色 ok
        if line.lstrip().startswith("SUMMARY "):
            if '"noWindow": true' in line or re.search(r'"parseFail":\s*[1-9]\d*', line):
                return "err"
            if re.search(r'"parseOk":\s*0\b', line):
                return "warn"
        m = re.search(r"\[done\] 退出码\s+(\d+)", line)
        if m and int(m.group(1)) != 0:
            return "err"
        if any(k in line for k in ("✗", "FAIL", "Error", "error", "Traceback", "Exception", "[error]")):
            return "err"
        if any(k in line for k in ("✓", "PASS", "OK", "成功", "就绪", "SUMMARY", "[done]")):
            return "ok"
        if any(k in line for k in ("警告", "WARN", "skip", "[模型]", "[停止]", "[完成]", "===")):
            return "warn"
        return "out"

    def term_insert(self, text, tag="out"):
        self.term.configure(state="normal")
        try:
            # 每条日志带时间戳；子进程已自带时间戳的不重复加。
            stamped = bool(text.strip() and not re.match(r"^\s*\[\d{2}:\d{2}:\d{2}\]", text))
            ts_lead = 0
            if stamped:
                lead = ""
                while text and text[0] in "\r\n":
                    lead += text[0]
                    text = text[1:]
                ts_lead = len(lead)
                text = lead + time.strftime("[%H:%M:%S] ") + text
            # 仅当用户停在底部时自动跟随；上滚查历史时不强行拽回。
            follow = self.term.yview()[1] >= 0.995
            anchor = self.term.index("end-1c")
            self.term.insert("end", text, tag)
            if stamped:
                # 只给时间戳上柔和色，正文仍保留各自的语义色（不改变文本内容与跟随/限长逻辑）
                self.term.tag_add("ts", f"{anchor}+{ts_lead}c", f"{anchor}+{ts_lead + 11}c")
            # 超出上限就删掉最早的行，只保留最近 MAX_LOG_LINES 行。
            # 必须在 state="normal" 时删除；自动跟随逻辑保持不变。
            try:
                total = int(str(self.term.index("end")).split(".")[0])
            except (ValueError, TypeError):
                total = 0
            if total > MAX_LOG_LINES:
                self.term.delete("1.0", f"{total - MAX_LOG_LINES + 1}.0")
            if follow:
                self.term.see("end")
        finally:
            self.term.configure(state="disabled")


# ---------------------------------------------------------------- 入口
def main():
    if "--selfcheck" in sys.argv:
        print(selfcheck_text())
        return
    guard = SingleInstance()
    if not guard.acquire():
        print("AutoPlay 已在运行，已激活现有窗口。")
        return
    root = tk.Tk()
    root.withdraw()
    root._instance_guard = guard
    App(root)
    root.after(0, root.deiconify)
    root.mainloop()


if __name__ == "__main__":
    main()
