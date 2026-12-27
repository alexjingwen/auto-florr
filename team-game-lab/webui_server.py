#!/usr/bin/env python3
"""AutoPlay Web UI 后端。

设计原则：界面换了，逻辑没换。本服务直接复用 console_app 的所有纯函数与
子进程构造逻辑（命令 argv list、host 校验、健康探测、单实例语义全部同源），
只把 tkinter 的「控件回填」换成结构化 JSON + 日志队列。

- 静态资源：web/ 下的 index.html / style.css / app.js / 图标
- API：/api/state、/api/model、/api/select、/api/mode、/api/controller、
      /api/scan、/api/add-local、/api/add-web、/api/service/*、/api/mc/server、
      /api/play、/api/stop、/api/icon、/api/shutdown
"""
import fcntl
import json
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import console_app as core
import ego_driver
from background_games import BackgroundGames
import mc_planner
import mc_stats
import mc_tasks

WEB_DIR = Path(__file__).resolve().parent / "web"
PORT = 8791
MAX_LOGS = 2000
SHUTDOWN_DELAY = 3.0
MC_STATS_FILE = core.APP_DIR / "mc-rounds.jsonl"
MISSION_STATUS = {
    "planning": ("规划中", "warn"), "running": ("执行中", "ok"),
    "paused": ("已暂停", "warn"), "blocked": ("受阻", "warn"),
    "failed": ("失败", "bad"), "completed": ("已完成", "good"),
    "cancelled": ("已停止", "muted"),
}
MISSION_FIELDS = ("missionId", "goal", "goalCount", "host", "port", "status", "phase", "instruction",
                  "progress", "target", "reason", "plan", "plannerCalls", "steps", "next",
                  "plannerModel", "plannerMs", "item", "completed", "research", "researchEnabled")


def now_ts():
    return time.strftime("%H:%M:%S")


def parse_int_strict(v, allow_str=False):
    """严格整数解析：接受 int / 整值 float；allow_str=True 时另接受纯数字字符串（表单输入用）。
    拒绝 bool、非整浮点、空值、对象及默认模式下的字符串数字。"""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v) if v.is_integer() else None
    if allow_str and isinstance(v, str):
        s = v.strip()
        if re.fullmatch(r"[+-]?\d+", s):
            return int(s)
    return None


def display_command(cmd):
    return core.cmd_display([v for v in cmd if not str(v).startswith(("--goal=", "--instruction="))])


class Backend:
    def __init__(self):
        self.models = []
        self.model = None
        self.local_items = []
        self.background = BackgroundGames(core.PY, core.AUTOPLAY, core.APP_DIR, core.ENV)
        self.web_options = []
        self.web_items = []
        self.selected_local = None
        self.selected_web = None
        # 默认走网页游戏：ego-browser 在独立浏览器进程里玩，不占用用户键鼠/桌面，
        # 开箱即用。本地游戏链路需游戏窗口且默认观察模式，容易空转，故不作为默认。
        self.mode = "web"
        self.auto_loop = False   # 后台自动玩：一回合结束后自动续跑，直到用户停止
        self.mc_loop = False     # Minecraft 后台协议玩（零键鼠/零桌面）
        self._loop_kind = None   # "web" | "mc"，决定续跑命令构造
        self._mc_target = "minecraft:default"
        self._mc_model = None
        self._mc_policy = "legacy"
        self._mc_frames = 1
        self._mc_planner = "off"
        paused = mc_tasks.latest_paused(core.APP_DIR / "missions")
        self.mc_mission = {k: paused[k] for k in MISSION_FIELDS if k in paused} if paused else None
        self.mc_stats = {"rounds": 0, "steps": 0, "parseOk": 0, "commandsSent": 0,
                         "escapes": 0, "travel": 0.0, "totalEscapes": 0,
                         "totalTravel": 0.0, "lastRound": None}
        self._mc_round_pending = False
        self._load_mc_stats()
        self.controller = "input"
        self.mc_host = "127.0.0.1"
        self.mc_port = "25565"
        self._started_mc_pid = None
        self.steps = 3
        self._steps_custom = False     # 用户手动设过步数后，选游戏不再静默覆盖
        self.allow_control = False

        self.web_result = None
        self.logs = []                 # [{id, ts, tag, text}]
        self._log_seq = 0
        self.log_lock = threading.Lock()
        self.q = queue.Queue()
        self.proc = None
        self.proc_lock = threading.Lock()
        self._start_lock = threading.Lock()
        self._service_lock = threading.Lock()
        self._generation = 0
        self._stopping = False         # 用户主动 stop 标记：rc 到达时按「已停止」处理而非失败
        self._pending_play = None
        self.health = self._empty_health()
        self.mc_probe = None
        self.run_status = {"text": "待机", "tone": "muted"}
        self._shutdown_at = 0.0

        self.reload_models()
        self.reload_games()
        self.steps = int((self.selected_web or {}).get("steps") or 3)
        self.mc_probe = core.run_json(core.MC_CONTROLLER, "probe", timeout=15)
        self.mc_server = core.run_json(core.MC_SERVER, "status", timeout=10) or {
            "ok": True, "running": False, "managed": False, "port": 25565,
            "version": "26.1", "hint": "本地服务端未启动，开始 MC 后台玩时自动拉起",
        }
        threading.Thread(target=self._health_loop, daemon=True).start()
        threading.Thread(target=self._pump, daemon=True).start()

    # ---------------------------------------------------------------- MC 每轮统计
    def _load_mc_stats(self):
        """服务重启后从 JSONL 恢复累计轮次/脱困次数/位移，保证统计不丢。"""
        mc_stats.load(MC_STATS_FILE, self.mc_stats)

    def _record_mc_round(self, rc):
        """每轮跑完自动落盘一行统计，并累加累计脱困次数与位移。"""
        mc_stats.record(MC_STATS_FILE, self.mc_stats, now_ts(), rc)

    def mc_stats_report(self, limit=20):
        """返回累计统计与最近 N 轮明细（供查询/报表）。"""
        return {"ok": True, "stats": dict(self.mc_stats),
                "file": str(MC_STATS_FILE),
                "recent": mc_stats.recent(MC_STATS_FILE, limit)}

    # ---------------------------------------------------------------- 图像规划模式的攻略刷新
    def mc_guides_report(self):
        enabled = (self.model or {}).get("id") == "mlx:lumine2" and os.getenv("AUTOPLAY_QWEN") != "0"
        return {"mode": "qwen", "refreshing": False, "enabled": enabled}

    def mc_refresh_guides(self, force=True, questions=None):
        d = core.APP_DIR / "guides/qwen"
        d.mkdir(parents=True, exist_ok=True)
        (d / "refresh.request").touch()
        return {"ok": True, "guideRefresh": {"changed": True}}

    def reload_models(self):
        self.models = core.run_json(core.MODELS, "list") or []
        cur = core.run_json(core.MODELS, "current") or {}
        self.model = next((m for m in self.models if m["id"] == cur.get("id")), None) \
            or (self.models[0] if self.models else None)

    def reload_games(self):
        self.local_items = core.run_json(core.LOCALGAMES, "scan") or []
        self.web_items = core.run_json(core.WEBGAMES, "list") or []
        if not self.selected_local or not any(g["id"] == self.selected_local["id"] for g in self.local_items):
            self.selected_local = self.local_items[0] if self.local_items else None
        if not self.selected_web or not any(g["id"] == self.selected_web["id"] for g in self.web_items):
            self.selected_web = self.web_items[0] if self.web_items else None

    def set_model(self, mid):
        if self.mc_loop and self._mc_planner == "qwen":
            return {"ok": False, "error": "请先停止千问规划任务再切换视觉模型"}
        m = next((x for x in self.models if x["id"] == mid), None)
        if not m:
            return {"ok": False, "error": "未找到该模型"}
        core.run_json(core.MODELS, "set", m["id"])
        self.model = m
        self.log(f"[模型] 已切换到 {m['name']}（{m['source']}）", "cmd")
        if m["drive"] == "none":
            self.log("[模型] 该模型不能看图，无法参与本地游戏决策", "warn")
        # 切模型后健康缓存立即失效，由后台线程下一拍刷新
        return {"ok": True}

    def select(self, mode, gid):
        items = self.local_items if mode == "local" else self.web_items
        it = next((x for x in items if x["id"] == gid), None)
        if not it:
            return {"ok": False, "error": "未找到该游戏"}
        if mode == "local":
            self.selected_local = it
        else:
            self.selected_web = it
        # 保留用户手设的步数；未手设时沿用该游戏默认步数
        if not self._steps_custom:
            self.steps = int(it.get("steps") or self.steps)
        self.q.put(("refresh", None))
        self.log(f"[选择] {'本地游戏' if mode == 'local' else '网页游戏'}：{it['name']}", "info")
        return {"ok": True}

    def set_mode(self, mode):
        if mode not in ("local", "web", "auto"):
            return {"ok": False, "error": "无效模式"}
        self.mode = mode
        if not self._steps_custom:
            item = self.selected_local if mode == "local" else self.selected_web
            self.steps = int((item or {}).get("steps") or 3)
        self.q.put(("refresh", None))
        return {"ok": True}

    def set_steps(self, steps):
        v = parse_int_strict(steps)
        if v is None:
            return {"ok": False, "error": "步数需为 1-100 的整数"}
        if not 1 <= v <= 100:
            return {"ok": False, "error": "步数需在 1-100 之间"}
        self.steps = v
        self._steps_custom = True
        return {"ok": True}

    def set_controller(self, value, host=None, port=None, allow=None):
        if value not in ("input", "mineflayer"):
            return {"ok": False, "error": "无效运行方式"}
        self.controller = value
        if host is not None:
            self.mc_host = str(host)
        if port is not None:
            self.mc_port = str(port)
        if allow is not None:
            self.allow_control = bool(allow)
        if value == "mineflayer" and self.allow_control:
            self.allow_control = False
        if value == "mineflayer" and not (self.mc_probe or {}).get("offscreenReady"):
            self.log("[视觉] 优先用第一人称体素简图，失败时才用状态图。实际画面类型见每步日志。", "warn")
        return {"ok": True}

    def scan(self):
        self.reload_games()
        self.mc_probe = core.run_json(core.MC_CONTROLLER, "probe", timeout=15)
        self.log(f"[检测] 已更新：本地游戏 {len(self.local_items)} 款 · 游戏网页 {len(self.web_items)} 个", "info")
        return {"ok": True}

    def add_local(self, path):
        path = str(path or "").strip()
        if not path:
            return {"ok": False, "error": "缺少路径"}
        r = core.run_json(core.LOCALGAMES, "add", path)
        self.reload_games()
        if r:
            self.log(f"[本地游戏] 已添加 {path}", "ok")
            return {"ok": True, "error": None}
        self.log(f"[本地游戏] 添加失败：{path}（不是可识别的 .app 或游戏目录）", "warn")
        return {"ok": False, "error": "添加失败，请确认是 .app 路径"}

    def add_web(self, url, name=None):
        url = str(url or "").strip()
        if not url:
            return {"ok": False, "error": "缺少网址"}
        if not url.startswith(("http://", "https://", "file://")):
            self.log(f"[网页游戏] 添加失败：网址需以 http/https/file 开头（{url}）", "warn")
            return {"ok": False, "error": "网址需以 http://、https:// 或 file:// 开头"}
        args = [url] + ([name] if name else [])
        r = core.run_json(core.WEBGAMES, "add", *args)
        self.reload_games()
        if r:
            self.log(f"[网页游戏] 已添加 {url}", "ok")
            return {"ok": True, "error": None}
        self.log(f"[网页游戏] 添加失败：{url}", "warn")
        return {"ok": False, "error": "添加失败（网址无效或写入失败）"}

    # ---------------------------------------------------------------- 日志
    def log(self, text, tag="out"):
        if not text:
            return
        with self.log_lock:
            for line in str(text).splitlines() or [""]:
                stamped = bool(line.strip() and not re.match(r"^\s*\[\d{2}:\d{2}:\d{2}\]", line))
                self._log_seq += 1
                self.logs.append({
                    "id": self._log_seq,
                    "ts": now_ts() if stamped else "",
                    "tag": tag or core.App._classify(line),
                    "text": line,
                })
            if len(self.logs) > MAX_LOGS:
                del self.logs[:len(self.logs) - MAX_LOGS]

    def logs_since(self, since):
        with self.log_lock:
            return [x for x in self.logs if x["id"] > since]

    # ---------------------------------------------------------------- 健康
    @staticmethod
    def _empty_health():
        return {"tone": "muted", "title": "检测中…", "sub": "正在检查模型与通道", "checks": [],
                "needMlx": False, "serviceNote": "未启动（MLX 模型需要；Ollama 模型不需要）"}

    def _health_loop(self):
        while True:
            try:
                self.health = self._compute_health()
            except Exception as e:
                self.log(f"[健康] 探测异常：{e}", "warn")
            time.sleep(2.5)

    def _compute_health(self):
        m = self.model
        h = core.service_health()
        tags = core.ollama_tags()
        mlx_loaded = bool(h and h.get("loaded"))
        ollama_online = tags is not None
        is_mlx = bool(m and m["kind"] == "mlx")
        is_ollama = bool(m and m["kind"] == "ollama")
        blind = bool(m and m.get("drive") == "none")
        incomplete = is_mlx and m.get("ready") is False
        protocol = self.controller == "mineflayer" or self.mc_loop or self._loop_kind == "mc"
        model_ok = (mlx_loaded and not incomplete) if is_mlx else (
            m["name"] in [x.get("name") for x in (tags or [])] if is_ollama else False)

        mc_port = None
        try:
            mc_port = int(self.mc_port)
        except (TypeError, ValueError):
            mc_port = 25565
        ok = {
            "infer": model_ok,
            "browser": ego_driver.available(),
            "gateway": core.port_open(3000),
            "engine": core.DESKTOP_PLAY.exists() and core.AUTOPLAY.exists()
                      and Path(core.NODE).exists() and (protocol or Path(core.CLICLICK).exists()),
            "static": core.static_ok(),
            "mc": core.port_open(mc_port) if 1 <= mc_port <= 65535 else False,
        }
        if blind:
            ok["infer"] = False

        if blind:
            texts = {"infer": "不能看图"}
        elif not m:
            texts = {"infer": "未选择模型"}
        elif incomplete:
            texts = {"infer": "权重不完整"}
        elif is_mlx:
            texts = {"infer": "已加载" if mlx_loaded else "未启动"}
        else:
            texts = {"infer": "在线" if ok["infer"] else
                     ("Ollama 无此模型" if ollama_online else "Ollama 未运行")}
        texts["browser"] = "已安装" if ok["browser"] else "未找到"
        texts["gateway"] = "端口可达" if ok["gateway"] else "未连接"
        texts["engine"] = "就绪" if ok["engine"] else "缺少依赖"
        texts["static"] = "在线 · 8899" if ok["static"] else "按需自动启动"
        texts["mc"] = f"在线 · {mc_port}" if ok["mc"] else "按需自动启动"

        if blind:
            h_infer = "换成带视觉的模型；游戏网页不受影响"
        elif not m:
            h_infer = "在模型下拉框选择一个模型"
        elif incomplete:
            h_infer = m.get("note") or "请检查 Lumine 2 MLX 权重目录"
        elif is_mlx and not mlx_loaded:
            h_infer = "点「启动模型」加载权重"
        elif is_ollama and not ok["infer"]:
            h_infer = "检查 Ollama 是否运行、是否已装该模型"
        else:
            h_infer = "模型已就绪"
        hints = {
            "infer": h_infer,
            "browser": "网页专用输入" if ok["browser"] else "请安装 ego-browser",
            "gateway": "自定义网页与在线游戏使用",
            "engine": ("检查 Node 与 Mineflayer 依赖" if protocol else "检查 node / cliclick 等依赖")
                      if not ok["engine"] else "本地驱动就绪",
            "static": "打开内置游戏网页时会自动启动" if not ok["static"] else "内置游戏网页可玩",
            "mc": "MC 后台玩时自动拉起本地 26.1 离线服务端" if not ok["mc"] else "协议 bot 可直连本地服务端",
        }
        labels = {"infer": "推理模型", "browser": "Ego Lite", "gateway": "网页模型网关", "engine": "本地驱动",
                  "static": "游戏服务", "mc": "MC 本地服"}
        optional = {"static", "mc"}
        checks = []
        web = self.mode in ("web", "auto")
        game = self.selected_web or {}
        needs_gateway = self.mode == "web" and game.get("id") not in ego_driver.LOCAL and game.get("engine") != "fps"
        if web:
            ok["static"] = all((ego_driver.ASSETS / "games-local" / (key + ".html")).is_file()
                               for key in ego_driver.LOCAL)
            texts["static"] = "6 款内置" if ok["static"] else "游戏文件缺失"
            labels["static"] = "本地资源"
            hints["static"] = "每局使用独立端口"
        if not needs_gateway:
            optional.add("gateway")
            texts["gateway"] = "本局无需模型"
        keys = ("browser", "static", "gateway") if web else ("infer", "engine", "mc")
        for key in keys:
            checks.append({
                "key": key, "label": labels[key], "ok": bool(ok[key]),
                "optional": key in optional, "text": texts[key], "hint": hints[key],
            })

        if web:
            if not ok["browser"]:
                title, tone, sub = "未找到 Ego Lite", "bad", "请安装 ego-browser 后重新检测"
            elif needs_gateway and not ok["gateway"]:
                title, tone, sub = "网页网关未连接", "warn", "请检查本机 3000 端口，或选择内置小游戏"
            elif needs_gateway:
                title, tone, sub = "通用网页模式", "good", "使用浏览器画面和本地模型判断操作"
            elif self.mode != "auto" and game.get("engine") == "fps":
                title, tone, sub = "3D 射击", "muted", "使用独立 Hybrid 引擎，需要本机安装对应运行环境"
            else:
                title, tone, sub = "网页游戏就绪", "good", "Ego Lite 在独立页面中操作，不接管桌面键鼠"
        elif not m:
            title, tone, sub = "未选择模型", "warn", "请在模型下拉框中选择一个可用模型"
        elif blind:
            title, tone, sub = "模型不可用 · 不能看图", "warn", \
                "当前模型是纯文本模型，玩不了本地游戏；换成带视觉的模型即可（游戏网页不受影响）"
        elif incomplete:
            title, tone, sub = "权重不完整", "warn", h_infer
        elif ok["engine"] and ok["infer"]:
            title, tone, sub = "运行正常", "good", f"{m['name']} 已就绪，可以开始自动玩"
        elif ok["engine"]:
            tone, title = "warn", "可运行 · 模型未就绪"
            if is_mlx:
                sub = "点「启动模型」加载权重后即可开始；也可直接点开始自动启动"
            elif is_ollama and not ollama_online:
                sub = "Ollama 未运行，请启动后重试"
            else:
                sub = "所选模型不可用，换一个模型或检查 Ollama"
        else:
            title, tone, sub = "环境异常", "bad", hints["engine"]

        return {"tone": tone, "title": title, "sub": sub, "checks": checks,
                "plannerConfigured": self.planner_configured(), "mlxLoaded": bool(mlx_loaded),
                "needMlx": bool(is_mlx and not mlx_loaded),
                "serviceNote": f"运行中 · {json.dumps(h, ensure_ascii=False)}" if mlx_loaded
                               else "未启动（MLX 模型需要；Ollama 模型不需要）"}

    # ---------------------------------------------------------------- 服务
    def start_service(self):
        h = core.service_health()
        if h and h.get("loaded"):
            if self._pending_play:
                self.q.put(("pending", True))
            return {"ok": True, "msg": "模型已就绪"}
        if not self._service_lock.acquire(blocking=False):
            return {"ok": True, "msg": "正在等待模型服务启动"}
        self.log("[模型] 正在启动推理服务…", "warn")
        threading.Thread(target=self._service_worker, daemon=True).start()
        return {"ok": True, "msg": "正在启动模型"}

    def _service_worker(self):
        log = core.ROOT / "minecraft/runs/app-service.log"
        lf = None
        model_name = Path((self.model or {}).get("path") or str(core.ROOT / "lumine2")).name
        try:
            cmd = core.mlx_service_cmd(self.model)
            log.parent.mkdir(parents=True, exist_ok=True)
            lf = open(log, "ab")
            p = subprocess.Popen(cmd, cwd=str(core.ROOT / "lumine2"), stdout=lf, stderr=subprocess.STDOUT,
                env=core.ENV, start_new_session=True)
            core.STATE_FILE.write_text(json.dumps({"pid": p.pid}, indent=2))
            self.q.put(("out", f"[模型] 启动 pid={p.pid} · {model_name}\n"))
            ok = False
            exited = False
            for _ in range(360):  # 19GB 权重预加载可能需数分钟
                if p.poll() is not None:
                    exited = True
                    break
                h = core.service_health()
                if h and h.get("loaded"):
                    ok = True
                    break
                time.sleep(0.5)
            msg = "[模型] ✓ 已就绪\n" if ok else (
                "[模型] ✗ 启动进程已退出（见 app-service.log）\n" if exited
                else "[模型] ✗ 加载超时（180s），详见 app-service.log\n")
            self.q.put(("out", msg))
            if self._pending_play:
                self.q.put(("pending", ok))
        except Exception as e:
            self.q.put(("out", f"[模型] ✗ {e}\n"))
            if self._pending_play:
                self.q.put(("pending", False))
        finally:
            self._service_lock.release()
            if lf is not None:
                lf.close()
            self.q.put(("refresh", None))

    @staticmethod
    def _service_pid():
        if not core.STATE_FILE.exists():
            return None
        try:
            pid = json.loads(core.STATE_FILE.read_text()).get("pid")
            if not pid:
                return None
            os.killpg(int(pid), 0)  # 探测进程组是否仍存在
            return int(pid)
        except (OSError, ValueError, TypeError):
            return None

    def stop_service(self):
        pid = self._service_pid()
        if not pid:
            core.STATE_FILE.unlink(missing_ok=True)
            self.health = self._compute_health()
            return {"ok": False, "error": "当前没有运行中的模型服务"}
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
            self.log(f"[服务] 已停止 pid={pid}", "warn")
            core.STATE_FILE.unlink(missing_ok=True)
        except Exception as e:
            self.log(f"[服务] 停止失败: {e}", "err")
        self.health = self._compute_health()
        return {"ok": True}

    # ---------------------------------------------------------------- 运行
    @staticmethod
    def planner_configured():
        return (os.getenv("AUTOPLAY_QWEN", "1") != "0" and
                (Path.home() / ".dsh/profiles/desktop/cordis.patch.yml").is_file())

    def start_play(self, payload):
        if not self._start_lock.acquire(blocking=False):
            return {"ok": False, "error": "已有任务正在启动"}
        try:
            return self._start_play(payload, self._generation)
        finally:
            self._start_lock.release()

    def _start_play(self, payload, generation):
        with self.proc_lock:
            if self.proc or self.mc_loop or self.auto_loop:
                return {"ok": False, "error": "已有任务在进行，请先停止或等待完成。"}

        # ── 第一段：只校验，不改任何状态（校验失败后 mode / autoLoop / steps 必须原样） ──
        if self._pending_play:
            return {"ok": False, "error": "模型还在启动，请等待或停止当前任务"}
        mode = payload.get("mode", self.mode)
        controller = payload.get("controller", self.controller)
        policy = payload.get("mcPolicy", "legacy")
        frames = parse_int_strict(payload.get("mcMlxFrames", 1))
        planner = payload.get("mcPlanner", "off")
        mc_goal = payload.get("mcGoal", "defeat_ender_dragon")
        count = payload.get("mcGoalCount", 3)
        resume_id = payload.get("mcResumeId")
        previous = self.mc_mission if resume_id is not None and self.mc_mission else {}
        research = payload.get("mcResearch", previous.get("researchEnabled", True))
        if planner != "off" and mode != "mc":
            return {"ok": False, "error": "千问规划只适用于 Minecraft 后台玩"}
        if planner == "off" and any(k in payload for k in ("mcResumeId", "mcGoal", "mcGoalCount", "mcResearch")):
            return {"ok": False, "error": "使用任务选项前请开启千问规划"}
        if mode == "mc" or (mode == "local" and controller == "mineflayer"):
            try:
                core.mc_control_args(policy, frames)
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
        if mode not in ("local", "web", "auto", "mc"):
            return {"ok": False, "error": "无效模式（可选 web / local / auto / mc）"}
        steps = parse_int_strict(payload.get("steps", self.steps))
        if steps is None:
            return {"ok": False, "error": "步数需填 1-100 的整数"}
        if not 1 <= steps <= 100:
            return {"ok": False, "error": "步数需在 1-100 之间"}

        host_raw = payload.get("mcHost", self.mc_host)
        port_raw = payload.get("mcPort", self.mc_port)
        allow_raw = payload.get("allowControl", self.allow_control)
        local_it = web_it = None
        mc_host = mc_port = None
        pre = None
        mc_target = None
        if mode == "mc":
            if self.background.minecraft_active():
                return {"ok": False, "error": "请先停止并行列表中的 Minecraft"}
            mc_model = self.model
            try:
                core.mc_planner_args((mc_model or {}).get("id"), policy, planner, mc_goal, count,
                                     resume_id, research)
                if planner == "qwen":
                    mc_planner.load_config()
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
            if not mc_model or mc_model["drive"] == "none":
                return {"ok": False, "error": "请先选择视觉模型。Lumine 2 的 MLX 权重需放在 ~/.dsh/team-game/lumine2，随后重新检测。"}
            if mc_model["kind"] == "mlx" and mc_model.get("ready") is False:
                return {"ok": False, "error": mc_model.get("note") or "缺少完整 MLX 权重"}
            if mc_model["kind"] == "ollama" and core.ollama_tags() is None:
                return {"ok": False, "error": "Ollama 未运行，请先启动 Ollama，或改用 MLX 模型"}
            mc_port = parse_int_strict(port_raw, allow_str=True)
            if mc_port is None or not 1 <= mc_port <= 65535:
                return {"ok": False, "error": "MC 端口需填 1-65535 的整数"}
            mc_host = str(host_raw or "127.0.0.1").strip() or "127.0.0.1"
            if not core.valid_mc_host(mc_host):
                return {"ok": False, "error": "MC 服地址只允许字母、数字、点、连字符和冒号（IPv6）"}
            if resume_id is not None:
                if (previous.get("status") != "paused" or previous.get("missionId") != resume_id
                        or previous.get("goal") != mc_goal or previous.get("goalCount") != count
                        or previous.get("host") != mc_host or str(previous.get("port")) != str(mc_port)):
                    return {"ok": False, "error": "只能在相同服务器、总目标和数量下继续上一次暂停的任务"}
            pre = core.run_json(core.MC_CONTROLLER, "probe", timeout=15)
            if not pre or not pre.get("ok"):
                hint = (pre or {}).get("hint") or \
                    f"cd {core.ROOT / 'minecraft' / 'mineflayer-bridge'} && npm install mineflayer"
                return {"ok": False, "error": f"Minecraft 免占用链路依赖不可用：{hint}"}
            mc_target = next((g["id"] for g in self.local_items if g.get("kind") == "minecraft"),
                             "minecraft:default")
        elif mode == "local":
            local_it = self.selected_local
            if not local_it:
                return {"ok": False, "error": "先选一款本地游戏，或点「添加应用」"}
            if not self.model or self.model["drive"] == "none":
                return {"ok": False, "error": "当前模型不能看图，请换一个视觉模型"}
            if self.model["kind"] == "mlx" and self.model.get("ready") is False:
                return {"ok": False, "error": self.model.get("note") or "缺少完整 MLX 权重"}
            if self.model["kind"] == "ollama" and core.ollama_tags() is None:
                return {"ok": False, "error": "Ollama 未运行，请先启动 Ollama，或改用 MLX 模型 / 游戏网页"}
            if controller not in ("input", "mineflayer"):
                return {"ok": False, "error": "无效运行方式"}
            if controller == "mineflayer":
                if local_it.get("kind") != "minecraft":
                    return {"ok": False, "error": "免占用模式目前只支持 Minecraft；请选 Minecraft 或切回原链路"}
                mc_port = parse_int_strict(port_raw, allow_str=True)
                if mc_port is None or not 1 <= mc_port <= 65535:
                    return {"ok": False, "error": "MC 端口需填 1-65535 的整数"}
                mc_host = str(host_raw or "127.0.0.1").strip() or "127.0.0.1"
                if not core.valid_mc_host(mc_host):
                    return {"ok": False, "error": "MC 服地址只允许字母、数字、点、连字符和冒号（IPv6）"}
                pre = core.run_json(core.MC_CONTROLLER, "probe", timeout=15)
                if not pre or not pre.get("ok"):
                    hint = (pre or {}).get("hint") or \
                        f"cd {core.ROOT / 'minecraft' / 'mineflayer-bridge'} && npm install mineflayer"
                    return {"ok": False, "error": f"Minecraft 免占用链路依赖不可用：{hint}"}
        elif mode == "web":
            web_it = self.selected_web
            if not web_it:
                return {"ok": False, "error": "先选一个网页游戏"}

        adaptive = mode in ("web", "auto") and payload.get("adaptive") is True
        goal = payload.get("goal", "")
        if not isinstance(goal, str) or len(goal) > 240 or "\0" in goal:
            return {"ok": False, "error": "目标需为 240 字以内的文本"}
        goal = goal.strip()
        if adaptive:
            if (web_it or {}).get("engine") == "fps":
                return {"ok": False, "error": "3D 射击请使用 Hybrid 引擎"}
            if not self.planner_configured():
                return {"ok": False, "error": "请配置 describe-image 并启用 Qwen"}
        if mode in ("web", "auto") and (web_it or {}).get("engine") != "fps":
            if not ego_driver.available():
                return {"ok": False, "error": "未找到 Ego Lite，请安装 ego-browser"}
            if not adaptive and mode == "web" and web_it["id"] not in ego_driver.LOCAL and not core.port_open(3000):
                return {"ok": False, "error": "网页模型网关未连接，请检查本机 3000 端口"}

        # ── 第二段：校验通过，提交状态并启动 ──
        with self.proc_lock:
            if generation != self._generation:
                return {"ok": False, "error": "启动已取消"}
            if planner == "qwen" and self.model != mc_model:
                return {"ok": False, "error": "视觉模型已变更，请重新开始任务"}
            self._generation += 1
            generation = self._generation
            self.web_options = ["--adaptive", "--goal=" + goal] if adaptive else []
            self.mode = "local" if mode == "mc" else mode
            # 网页轮换与原有 MC 图像规划自动续跑。观察、直控和千问任务每次只跑一轮。
            self.auto_loop = mode == "auto" or (mode == "mc" and policy == "legacy")
            self.mc_loop = mode == "mc"
            self._loop_kind = "mc" if mode == "mc" else ("web" if mode == "auto" else None)
            self._mc_policy, self._mc_frames = policy, frames
            self._mc_planner = planner
            self._mc_round_pending = False
            if planner == "qwen":
                self.mc_mission = dict(previous,
                                       missionId=resume_id, goal=mc_goal, goalCount=count,
                                       host=mc_host, port=mc_port, status="planning", reason="",
                                       researchEnabled=research, research="")
            self.steps = steps

        if mode == "mc":
            # 自动确保本地 26.1 离线服务端在线（已在线则复用，不重复起 java）。
            self.log(f"\n=== Minecraft 后台玩 · 每回合 {steps} 步 · 协议控制（零键鼠 / 零桌面） ===", "cmd")
            sr = core.run_json(core.MC_SERVER, "start", "--port", str(mc_port), timeout=75)
            if sr:
                self._remember_mc_start(sr)
            if generation != self._generation:
                return {"ok": False, "error": "启动已取消"}
            if not sr or not sr.get("ok"):
                self.auto_loop = False
                self.mc_loop = False
                self._loop_kind = None
                err = (sr or {}).get("error") or "本地 MC 服务端启动失败"
                if planner == "qwen":
                    self.mc_mission = dict(self.mc_mission, status="paused" if resume_id else "failed",
                                           reason=err)
                self.log(f"[MC 服] ✗ {err}", "err")
                self.set_run("MC 服未就绪", "bad")
                return {"ok": False, "error": err}
            self.mc_server = sr.get("status") or core.run_json(core.MC_SERVER, "status", timeout=10)
            self.log("[MC 服] " + ("复用已运行的本地服务端" if sr.get("reused")
                                 else "已启动本地 26.1 离线服务端"), "ok")
            self.mc_probe = pre
            self._mc_target = mc_target
            self._mc_model = mc_model["id"]
            self.mc_host = mc_host
            self.mc_port = str(mc_port)
            if not pre.get("offscreenReady"):
                self.log("[视觉] 优先用第一人称体素简图，失败时才用状态图。实际画面类型见每步日志。", "warn")
            self.log("[安全] 不截屏、不动键鼠、不启动客户端、不占用户桌面", "warn")
            cmd = core.build_mc_auto_cmd(core.PY, core.DESKTOP_PLAY, mc_target, steps,
                                         self._mc_model, host=mc_host, port=mc_port,
                                         policy=policy, frames=frames, planner=planner,
                                         goal=mc_goal, goal_count=count, resume_id=resume_id,
                                         research=research)
            self.log(f"[命令] {display_command(cmd)}", "info")
            if mc_model["kind"] == "mlx":
                h = core.service_health()
                if not (h and h.get("loaded")):
                    with self.proc_lock:
                        if generation != self._generation:
                            return {"ok": False, "error": "启动已取消"}
                        self._pending_play = (cmd, "Minecraft 后台玩", "mc", generation)
                    self.log("[模型] 推理服务未就绪，先自动启动…", "warn")
                    self.set_run("正在启动模型…", "warn")
                    self.start_service()
                    return {"ok": True, "msg": "正在启动模型，就绪后自动继续"}
            with self.proc_lock:
                if generation != self._generation:
                    return {"ok": False, "error": "启动已取消"}
                self.set_run("MC 后台玩中…", "ok")
        elif mode == "auto":
            # 后台自动玩：自动轮转零依赖网页游戏，不占键鼠/桌面。
            self.log(f"\n=== 后台自动玩 · 每回合 {steps} 步 · 自动轮转网页游戏 ===", "cmd")
            self.log("[安全] 后台模式：ego-browser 独立进程操作页面，不占用键鼠、不弹前台", "warn")
            cmd = core.build_auto_cmd(core.PY, core.AUTOPLAY, steps) + self.web_options
            self.log(f"[命令] {display_command(cmd)}", "info")
            self.set_run("后台自动玩中…", "ok")
        elif mode == "local":
            self.set_controller(controller, host_raw, port_raw, allow_raw)
            self.log(f"\n=== 本地游戏：{local_it['name']} · {steps} 步 · {self.model['name']} ===", "cmd")
            if controller == "mineflayer":
                self.mc_probe = pre
                if not pre.get("offscreenReady"):
                    self.log("[视觉] 优先用第一人称体素简图，失败时才用状态图。实际画面类型见每步日志。", "warn")
                if self.allow_control:
                    self.log("[安全] 免占用模式忽略接管键鼠", "warn")
                    self.allow_control = False
                cmd = core.build_local_cmd(core.PY, core.DESKTOP_PLAY, local_it["id"], steps, self.model["id"],
                                           controller="mineflayer", host=mc_host, port=mc_port,
                                           policy=policy, frames=frames)
                if goal:
                    cmd.append("--instruction=" + goal)
                self.log("[安全] 免占用模式：不截屏、不动键鼠、不启动客户端、不占桌面", "warn")
                self.set_run("正在连接 MC 服…", "warn")
            else:
                control = bool(self.allow_control)
                cmd = core.build_local_cmd(core.PY, core.DESKTOP_PLAY, local_it["id"], steps, self.model["id"],
                                           allow_control=control)
                if goal:
                    cmd.append("--instruction=" + goal)
                if control:
                    self.log("[安全] 已允许接管键鼠：会移动鼠标、按键，并启动游戏", "warn")
                    self.set_run("正在启动游戏…", "warn")
                else:
                    self.log("[安全] 观察模式：只判读画面，不移动鼠标、不按键、不启动游戏", "warn")
                    self.set_run("正在观察…", "warn")
            self.log(f"[命令] {display_command(cmd)}", "info")
            if self.model["kind"] == "mlx":
                h = core.service_health()
                if not (h and h.get("loaded")):
                    with self.proc_lock:
                        if generation != self._generation:
                            return {"ok": False, "error": "启动已取消"}
                        self._pending_play = (cmd, local_it["name"], "local", generation)
                    self.log("[模型] 推理服务未就绪，先自动启动…", "warn")
                    self.set_run("正在启动模型…", "warn")
                    self.start_service()
                    return {"ok": True, "msg": "正在启动模型，就绪后自动继续"}
        else:
            self.log(f"\n=== 网页游戏：{web_it['name']} · {steps} 步 ===", "cmd")
            cmd = core.build_web_cmd(core.PY, core.AUTOPLAY, web_it["id"], steps) + self.web_options
            self.set_run("正在自动玩…", "warn")

        self._run_bg(cmd, str(core.APP_DIR), generation)
        return {"ok": True}

    def set_run(self, text, tone):
        self.run_status = {"text": text, "tone": tone}

    def _run_bg(self, cmd, cwd, generation):
        threading.Thread(target=self._worker, args=(cmd, cwd, generation), daemon=True).start()

    def _worker(self, cmd, cwd, generation):
        try:
            # 停止与创建、登记子进程互斥，取消后旧线程不能再启动 bot。
            with self.proc_lock:
                if generation != self._generation or self.proc is not None:
                    return
                env = core.ENV
                if (self.mc_loop and self._mc_planner == "qwen"
                        and cmd[:2] == [str(core.PY), str(core.DESKTOP_PLAY)]
                        and core.cmd_has(cmd, "--mc-planner", "qwen")):
                    env = dict(core.ENV)
                    for k in ("AUTOPLAY_QWEN_BASE_URL", "AUTOPLAY_QWEN_MODEL", "AUTOPLAY_QWEN_API_KEY"):
                        if k in os.environ:
                            env[k] = os.environ[k]
                p = subprocess.Popen(cmd, shell=isinstance(cmd, str), cwd=cwd, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, bufsize=1,
                                     env=env, start_new_session=True)
                self.proc = p
            cmd_lock = core.APP_DIR / ".command-pgid"
            try:
                cmd_lock.write_text(json.dumps({"pgid": os.getpgid(p.pid), "pid": p.pid}))
            except Exception:
                pass
            for line in p.stdout:
                self.q.put(("out", line))
            rc = p.wait()
            cmd_lock.unlink(missing_ok=True)
            self.q.put(("rc", rc))
        except Exception as e:
            (core.APP_DIR / ".command-pgid").unlink(missing_ok=True)
            self.q.put(("out", f"[异常] {e}\n"))
            self.q.put(("rc", -1))

    def _auto_continue(self, generation):
        """后台自动玩：延迟后自动触发下一回合（不再重复走 start_play 的模式判断）。"""
        time.sleep(3)
        if not self.auto_loop or generation != self._generation:
            return
        with self.proc_lock:
            if self.proc and self.proc.poll() is None:
                return
        steps = self.steps
        if self._loop_kind == "mc":
            cmd = core.build_mc_auto_cmd(core.PY, core.DESKTOP_PLAY, self._mc_target, steps,
                                         self._mc_model, host=self.mc_host, port=self.mc_port,
                                         policy=self._mc_policy, frames=self._mc_frames)
            label = "Minecraft 后台玩"
            running_text = "MC 后台玩中…"
        else:
            cmd = core.build_auto_cmd(core.PY, core.AUTOPLAY, steps) + self.web_options
            label = "后台自动玩"
            running_text = "后台自动玩中…"
        self.log(f"\n=== {label} · 下一回合 · {steps} 步 ===", "cmd")
        # 新回合真正开始后立刻回到「运行中」文案（否则第 2 回合起仍停在「准备下一回合…」）
        self.set_run(running_text, "ok")
        self._run_bg(cmd, str(core.APP_DIR), generation)

    def _kill_proc(self, sig):
        with self.proc_lock:
            if sig == signal.SIGTERM:
                # 关闭会话时一并撤销仍在等模型、服务端或下一轮的任务。
                self._generation += 1
                self.auto_loop = self.mc_loop = False
                self._loop_kind = None
                self._pending_play = None
            p = self.proc
        if p and p.poll() is None:
            try:
                os.killpg(os.getpgid(p.pid), sig)
                return True
            except Exception:
                return False
        return False

    def shutdown_cleanup(self):
        """服务退出前终止正在跑的任务进程组，避免关窗后子进程（autoplay.py / ego-browser / mc_bridge）成为孤儿。"""
        if self._kill_proc(signal.SIGTERM):
            for _ in range(12):
                with self.proc_lock:
                    p = self.proc
                if not p or p.poll() is not None:
                    break
                time.sleep(0.1)
            self._kill_proc(signal.SIGKILL)
        if hasattr(self, "background"):
            self.background.shutdown()
        # A preview or a second process must never stop a shared server.
        if self._started_mc_pid:
            core.run_json(core.MC_SERVER, "stop", "--expected-pid",
                          str(self._started_mc_pid), timeout=15)
            self._started_mc_pid = None

    def _remember_mc_start(self, result):
        if result.get("ok") and result.get("reused") is False:
            self._started_mc_pid = (result.get("status") or {}).get("pid")

    def stop_command(self):
        # 停止后台自动玩 / MC 后台玩：先关续跑标志（即使在回合间隙也算成功），再杀当前进程
        with self.proc_lock:
            self._generation += 1
            was_auto = self.auto_loop or self.mc_loop or bool(self._pending_play) or self._start_lock.locked()
            if self.mc_loop and self._mc_planner == "qwen":
                self.mc_mission = dict(self.mc_mission, status="cancelled", reason="用户已停止任务")
            self._pending_play = None
            self.auto_loop = self.mc_loop = False
            self._loop_kind = None
            self._mc_round_pending = False
            p = self.proc
            # 进程已退出但 rc 仍在队列中时，也不能把用户的停止覆盖成成功。
            self._stopping = p is not None
        if p and p.poll() is None:
            try:
                os.killpg(os.getpgid(p.pid), signal.SIGTERM)
                self.log("[停止] 正在停止当前任务…", "warn")
                self.set_run("正在停止…", "warn")
                return {"ok": True}
            except Exception as e:
                with self.proc_lock:
                    self._stopping = False
                self.log(f"[停止] 失败: {e}", "err")
                return {"ok": False, "error": str(e)}
        if was_auto:
            self.log("[停止] 已结束后台自动玩（当前处于回合间隙）", "warn")
            self.set_run("已停止", "muted")
            return {"ok": True}
        return {"ok": False, "error": "当前没有运行中的任务"}

    def background_control(self, data):
        if isinstance(data,dict) and data.get('game')=='minecraft' and data.get('action')=='start':
            if self.mc_loop or self._loop_kind=='mc':
                return dict(ok=False,error='主任务正在运行 Minecraft')
            if self.mc_host not in ('127.0.0.1','localhost','::1'):
                return dict(ok=False,error='并行 Minecraft 使用内置本地服，请先切回本地地址')
            result=self.mc_server_action('start',self.mc_port)
            if not result.get('ok'):
                return result
            self.background.mc_port=int(self.mc_port)
        return self.background.control(data)

    def mc_server_action(self, action, port=None):
        """手动启停内置本地 MC 服务端；MC 后台玩进行中不允许直接关服。"""
        if action not in ("start", "stop", "status"):
            return {"ok": False, "error": "无效操作"}
        if action == "stop" and (self.mc_loop or self._loop_kind == "mc" or self.background.minecraft_active()):
            return {"ok": False, "error": "请先停止 MC 后台玩，再关闭本地服务端"}
        p = port if port is not None else self.mc_port
        args = ["--port", str(p)] if action != "stop" else []
        r = core.run_json(core.MC_SERVER, action, *args, timeout=75)
        if not r or not r.get("ok"):
            return {"ok": False, "error": (r or {}).get("error") or "MC 服务端操作失败"}
        if action == "start":
            self._remember_mc_start(r)
        elif action == "stop":
            self._started_mc_pid = None
        self.mc_server = core.run_json(core.MC_SERVER, "status", "--port", str(p), timeout=10) or r.get("status") or self.mc_server
        self.health = self._compute_health()
        self.log(f"[MC 服] {'已启动' if action == 'start' else '已停止'} · 端口 {p}",
                 "ok" if action == "start" else "warn")
        return {"ok": True, "mcServer": self.mc_server}

    def _mission_update(self, update):
        if not isinstance(update, dict):
            return False
        ident, status = update.get("missionId"), update.get("status")
        if (not isinstance(ident, str) or not re.fullmatch(r"[0-9a-f]{32}", ident)
                or not isinstance(status, str) or status not in MISSION_STATUS):
            return False
        with self.proc_lock:
            if not self.mc_loop or self._mc_planner != "qwen":
                return False
            prior = self.mc_mission
            if prior.get("missionId") not in (None, ident) or any(
                    update.get(k, prior[k]) != prior[k] for k in ("goal", "goalCount", "host", "port")):
                return False
            # 仅展示子进程的公开摘要。服务器、原始目标和数量取自本轮已校验参数。
            self.mc_mission = {**prior, **{k: update[k] for k in MISSION_FIELDS if k in update}}
            if status in ("running", "planning"):
                label, tone = MISSION_STATUS[status]
                self.set_run(f"千问规划 · {label}", tone)
            return True

    def _finish_mission(self, rc):
        """需有任务终态与退出码相互印证，达到步数上限只暂停。调用方持有 proc_lock。"""
        mission = self.mc_mission
        status = mission["status"]
        expected_rc = {"completed": 0, "paused": 3, "blocked": 3, "cancelled": 130,
                       "failed": 1}
        bad_count = (status == "completed" and mission["goal"] == "collect_oak" and
                     (type(mission.get("progress")) is not int or mission["progress"] < mission["goalCount"]))
        if bad_count or (status != "failed" and (not self._mc_round_pending or expected_rc.get(status) != rc)):
            status = "failed"
            self.mc_mission = dict(self.mc_mission, status=status, reason="进程未返回有效的任务结果")
        if self._mc_round_pending:
            self._record_mc_round(rc)
        self._mc_round_pending = False
        self.mc_loop = self.auto_loop = False
        self._loop_kind = None
        label, tone = MISSION_STATUS[status]
        self.set_run(f"千问规划 · {label}", tone)
        tag = "ok" if status == "completed" else "err" if status == "failed" else "warn"
        self.log(f"[千问规划] {label} {self.mc_mission.get('reason') or ''}".rstrip(), tag)

    def _pump(self):
        while True:
            try:
                kind, val = self.q.get(timeout=0.2)
            except queue.Empty:
                continue
            if kind == "out":
                if str(val).startswith(ego_driver.PREFIX):
                    try:
                        result = json.loads(val[len(ego_driver.PREFIX):])
                        name = next((g["name"] for g in self.web_items if g["id"] == result["game"]), "自定义")
                        self.web_result = dict(result, name=name)
                        self.log(f"[网页] {name} · {result['steps']} 步 · {result['stopped']}", "ok")
                        continue
                    except (KeyError, TypeError, ValueError):
                        self.log("[网页] 无法解析本轮结果", "warn")
                        continue
                if self._mc_planner == "qwen" and str(val).startswith("MISSION "):
                    try:
                        self._mission_update(json.loads(val[8:]))
                    except ValueError:
                        self.log("[千问规划] 进度记录格式错误", "warn")
                    continue
                if not (self._mc_planner == "qwen" and str(val).startswith("SUMMARY ")):
                    self.log(val, core.App._classify(val))
                if self._loop_kind == "mc" and str(val).startswith("SUMMARY "):
                    try:
                        s = json.loads(str(val).split("SUMMARY ", 1)[1])
                        if not isinstance(s, dict):
                            continue
                        if self._mc_planner == "qwen" and not self._mission_update(s.get("mission")):
                            self.log("[千问规划] 缺少有效的任务结果", "warn")
                            continue
                        st = self.mc_stats
                        self.mc_stats = {
                            "rounds": st["rounds"] + 1,
                            "steps": int(s.get("steps") or 0),
                            "parseOk": int(s.get("parseOk") or 0),
                            "commandsSent": int(s.get("commandsSent") or 0),
                            "escapes": int(s.get("escapes") or 0),
                            "travel": round(float(s.get("travel") or 0), 2),
                            "totalEscapes": st.get("totalEscapes", 0),
                            "totalTravel": st.get("totalTravel", 0.0),
                            "lastRound": now_ts(),
                            **{k: s.get(k) for k in mc_stats.MODEL_METRICS},
                        }
                        self._mc_round_pending = True
                    except (ValueError, TypeError, KeyError):
                        pass
            elif kind == "rc":
                ok = val == 0
                with self.proc_lock:
                    was_stopping = self._stopping
                    self._stopping = False
                    self.proc = None
                    finished_mission = self.mc_loop and self._mc_planner == "qwen" and not was_stopping
                    if finished_mission:
                        self._finish_mission(val)
                if finished_mission:
                    self.health = self._compute_health()
                    continue
                if was_stopping:
                    # 用户主动停止：不是失败，也不触发续跑、不写红色「上次失败」
                    self.log(f"[停止] 已停止（进程退出码 {val}）", "warn")
                    self.set_run("已停止", "muted")
                    self.health = self._compute_health()
                    continue
                has_summary = self._loop_kind == "mc" and self._mc_round_pending
                if has_summary:
                    self._mc_round_pending = False
                    self._record_mc_round(val)
                    st = self.mc_stats
                    self.log(f"\n[完成] 第 {st['rounds']} 轮 · {st['parseOk']}/{st['steps']} 解析成功 · "
                             f"{st['commandsSent']} 步实际输入 · "
                             f"位移 {st['travel']:.1f} 格(累计 {st['totalTravel']:.1f}) · 退出码 {val}",
                             "ok" if ok else "err")
                else:
                    self.log(f"\n[完成] 退出码 {val}", "ok" if ok else "err")
                # 后台自动玩 / MC 后台玩：一回合正常结束后稍等片刻自动续跑下一回合。
                if self.auto_loop and ok:
                    label = "MC 后台玩" if self._loop_kind == "mc" else "后台自动玩"
                    self.set_run(f"{label}中 · 准备下一回合…", "ok")
                    self.log("[后台] 3 秒后自动开始下一回合（点停止可随时结束）", "info")
                    threading.Thread(target=self._auto_continue, args=(self._generation,), daemon=True).start()
                else:
                    if self.mc_loop and not self.auto_loop:
                        self.mc_loop = False
                        self._loop_kind = None
                    if self.auto_loop and not ok:
                        self.log("[后台] 本回合失败，停止自动续跑", "warn")
                        self.auto_loop = False
                        self.mc_loop = False
                        self._loop_kind = None
                    self.set_run(f"上次{'运行结束' if ok else '运行失败'} · {now_ts()}", "good" if ok else "bad")
                self.health = self._compute_health()
            elif kind == "refresh":
                self.health = self._compute_health()
            elif kind == "pending":
                pending, self._pending_play = self._pending_play, None
                if not pending:
                    continue
                cmd, name, mode, generation = pending
                if generation != self._generation:
                    continue
                if val:
                    self.log("[模型] 就绪，继续", "ok")
                    if mode == "mc":
                        self.set_run("MC 后台玩中…", "ok")
                    elif core.cmd_has(cmd, "--controller", "mineflayer"):
                        self.set_run("正在连接 MC 服…", "warn")
                    else:
                        self.set_run("正在启动游戏…" if core.cmd_has(cmd, "--allow-control") else "正在观察…", "warn")
                    self._run_bg(cmd, str(core.APP_DIR), generation)
                else:
                    self.auto_loop = self.mc_loop = False
                    self._loop_kind = None
                    if mode == "mc" and self._mc_planner == "qwen":
                        self.mc_mission = dict(self.mc_mission,
                                               status="paused" if self.mc_mission.get("missionId") else "failed",
                                               reason="Lumine 2 启动失败")
                    self.set_run("模型未就绪", "bad")
                    self.log("[模型] 启动失败，未开始任务", "err")

    # ---------------------------------------------------------------- 状态输出
    def state(self, since=0):
        with self.proc_lock:
            running = bool(self.proc and self.proc.poll() is None)
        return {
            "ok": True,
            "models": self.models,
            "model": self.model,
            "modelLabel": core.App._model_label(self.model) if self.model else "没有可用模型 · 请先添加模型",
            "localGames": self.local_items,
            "webGames": self.web_items,
            "webResult": self.web_result,
            "background": self.background.snapshot(),
            "selectedLocal": self.selected_local["id"] if self.selected_local else None,
            "selectedWeb": self.selected_web["id"] if self.selected_web else None,
            "mode": self.mode,
            "autoLoop": self.auto_loop,
            "mcLoop": self.mc_loop,
            "mcPolicy": self._mc_policy,
            "mcMlxFrames": self._mc_frames,
            "mcPlanner": self._mc_planner,
            "mcMission": self.mc_mission,
            "mcStats": dict(self.mc_stats),
            "mcGuides": self.mc_guides_report(),
            "mcServer": dict(self.mc_server or {}),
            "controller": self.controller,
            "mcHost": self.mc_host, "mcPort": self.mc_port,
            "steps": self.steps, "allowControl": self.allow_control,
            "health": self.health,
            "serviceRunning": bool(self._service_pid()),
            "mcProbe": self.mc_probe,
            "running": running,
            "runStatus": self.run_status,
            "logs": self.logs_since(since),
            "logCursor": self._log_seq,
        }

    def request_shutdown(self):
        self._shutdown_at = time.time() + SHUTDOWN_DELAY

    def should_shutdown(self):
        return self._shutdown_at and time.time() >= self._shutdown_at


BACKEND = None


class Handler(BaseHTTPRequestHandler):
    server_version = "AutoPlay/2.0"

    def log_message(self, fmt, *args):
        pass  # 静默，避免污染日志

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json_body(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
            return json.loads(self.rfile.read(n) or b"{}") if n else {}
        except Exception:
            return {}

    def do_GET(self):
        u = urlparse(self.path)
        path = u.path
        if path == "/api/training" or path.startswith("/api/training/"):
            import training_view
            try:
                if path == "/api/training":
                    return self._send(200,training_view.snapshot())
                data=training_view.frame(path)
                if data:return self._send(200,data,"image/png")
                return self._send(404,{"ok":False})
            except (ValueError,OSError,KeyError,TypeError):
                return self._send(503,{"ok":False})
        if path == "/api/mc/stats":
            limit = parse_int_strict(parse_qs(u.query).get("limit", ["20"])[0])
            return self._send(200, BACKEND.mc_stats_report(limit or 20))
        if path == "/api/mc/guides":
            return self._send(200, BACKEND.mc_guides_report())
        if path == "/api/state":
            qs = parse_qs(u.query)
            try:
                since = int(qs.get("since", ["0"])[0])
            except ValueError:
                since = 0
            if BACKEND._shutdown_at:
                BACKEND._shutdown_at = 0.0  # 有新轮询，取消退出
            return self._send(200, BACKEND.state(since))
        if path == "/api/icon":
            raw = parse_qs(u.query).get("path", [""])[0]
            fp = Path(unquote(raw))
            try:
                fp = fp.resolve()
                if fp.is_file() and fp.suffix.lower() in (".png", ".jpg", ".jpeg", ".gif"):
                    ctype = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                             ".gif": "image/gif"}[fp.suffix.lower()]
                    return self._send(200, fp.read_bytes(), ctype)
            except Exception:
                pass
            return self._send(404, {"ok": False})
        if path == "/favicon.ico":
            return self._send(204, b"", "image/x-icon")

        # 静态资源
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        safe = re.sub(r"[^A-Za-z0-9._/-]", "", rel)
        fp = (WEB_DIR / safe).resolve()
        if not str(fp).startswith(str(WEB_DIR.resolve())) or not fp.is_file():
            return self._send(404, {"error": "not found"})
        ctype = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                 ".js": "application/javascript; charset=utf-8", ".svg": "image/svg+xml"}.get(fp.suffix, "application/octet-stream")
        return self._send(200, fp.read_bytes(), ctype)

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/background":
            origin = self.headers.get("Origin")
            if (self.headers.get_content_type() != "application/json" or
                    (origin and origin not in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"))):
                return self._send(403, {"ok": False, "error": "只接受本地界面请求"})
        b = self._json_body()
        routes = {
            "/api/model": lambda: BACKEND.set_model(b.get("id")),
            "/api/select": lambda: BACKEND.select(b.get("mode", BACKEND.mode), b.get("id")),
            "/api/mode": lambda: BACKEND.set_mode(b.get("mode")),
            "/api/steps": lambda: BACKEND.set_steps(b["steps"]) if "steps" in b else
                {"ok": False, "error": "步数需为 1-100 的整数"},
            "/api/controller": lambda: BACKEND.set_controller(
                b.get("value"), b.get("mcHost"), b.get("mcPort"), b.get("allowControl")),
            "/api/scan": lambda: BACKEND.scan(),
            "/api/add-local": lambda: BACKEND.add_local(b.get("path")),
            "/api/add-web": lambda: BACKEND.add_web(b.get("url"), b.get("name")),
            "/api/service/start": lambda: BACKEND.start_service(),
            "/api/service/stop": lambda: BACKEND.stop_service(),
            "/api/mc/server": lambda: BACKEND.mc_server_action(
                b.get("action", "status"), b.get("port")),
            "/api/mc/guides/refresh": lambda: BACKEND.mc_refresh_guides(
                force=b.get("force", True) is not False, questions=b.get("questions")),
            "/api/background": lambda: BACKEND.background_control(b),
            "/api/play": lambda: BACKEND.start_play(b),
            "/api/stop": lambda: BACKEND.stop_command(),
            "/api/shutdown": lambda: (BACKEND.request_shutdown(), {"ok": True})[1],
        }
        fn = routes.get(path)
        if not fn:
            return self._send(404, {"ok": False, "error": "not found"})
        try:
            return self._send(200, fn())
        except Exception as e:
            return self._send(200, {"ok": False, "error": str(e)})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    global BACKEND
    core.APP_DIR.mkdir(parents=True, exist_ok=True)
    # 独占锁：防止 launcher 与手工后台常驻命令同时拉起两个 webui_server。
    lock_path = core.APP_DIR / ".webui.lock"
    lock_fd = open(lock_path, "a+")
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("[webui] 已有实例在运行，本实例退出", flush=True)
        lock_fd.close()
        return
    BACKEND = Backend()
    srv = Server(("127.0.0.1", PORT), Handler)

    def watch():
        while not BACKEND.should_shutdown():
            time.sleep(0.5)
        BACKEND.shutdown_cleanup()
        srv.shutdown()

    threading.Thread(target=watch, daemon=True).start()
    try:
        srv.serve_forever()
    finally:
        srv.server_close()
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        except Exception:
            pass
        lock_fd.close()
    BACKEND.log("[系统] 服务已退出", "info")


if __name__ == "__main__":
    main()
