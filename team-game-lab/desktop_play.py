#!/usr/bin/env python3
"""本地游戏视觉驱动：截图 → 所选模型决策 → 键鼠/协议执行 → 下一帧。

两种控制器：
  --controller input        原链路：窗口级（或全屏）截图 → 模型 → 可选 cliclick。
                            默认只观察，不移动鼠标、不按键、不启动/激活游戏。
  --controller mineflayer   Minecraft 零占用链路：Mineflayer 协议 bot + 离屏 bot 视角，
                            不调用 screencapture / cliclick / open，不显示客户端窗口。

用法：
  python3 desktop_play.py --target "minecraft:26.4" --steps 3                 # 只观察，不动键鼠
  python3 desktop_play.py --target "..." --steps 3 --allow-control            # 显式允许接管键鼠
  python3 desktop_play.py --target ... --controller mineflayer --steps 3       # 零物理键鼠 + 零桌面占用

安全：**默认只判读画面，不移动鼠标、不按键、不启动游戏**。
窗口级抓帧（ctypes + CoreGraphics 枚举窗口，screencapture -l）只服务 input 链路：
它不切前台、不激活窗口；失败时明确报错并跳过该步，**默认绝不回退全屏截图**
（仅显式 --allow-fullscreen-fallback 时才可能截到用户桌面）。
mineflayer 链路完全不碰屏幕与桌面。
"""
import argparse
import ctypes
import ctypes.util
import json
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

SRC = Path(__file__).resolve().parent
ROOT = Path.home() / ".dsh" / "team-game"
sys.path.insert(0, str(SRC))

from adaptive_loop import AdaptiveLoop, InventoryGoal
import localgames  # noqa: E402
import models  # noqa: E402
import mc_controller  # noqa: E402
import mc_guide  # noqa: E402
import mc_tasks  # noqa: E402

SHOT_W, SHOT_H = 1280, 720
RUNS = ROOT / "app" / "runs"

KEYMAP = {
    "Left": "left", "Right": "right", "Up": "up", "Down": "down",
    "Space": "space", "Esc": "escape", "Escape": "escape", "Enter": "return",
    "Return": "return", "Tab": "tab", "Backspace": "delete",
    "Ctrl": "ctrl", "Alt": "alt", "Shift": "shift", "Cmd": "command",
    "W": "w", "A": "a", "S": "s", "D": "d", "E": "e", "Q": "q", "F": "f", "R": "r",
}
KEYMAP.update({c: c for c in "abcdefghijklmnopqrstuvwxyz"})
KEYMAP.update({str(i): str(i) for i in range(10)})

# CoreGraphics / CoreFoundation 常量，避免依赖 pyobjc 或新增 pip 包
K_CG_WINDOW_LIST_OPTION_ON_SCREEN_ONLY = 1
K_CG_NULL_WINDOW_ID = 0
K_CF_NUMBER_S_INT64 = 4          # CFNumberGetValue：窗口号/PID/layer
K_CF_NUMBER_FLOAT64 = 6          # 边界 CGRect 的 X/Y/Width/Height
K_CF_STRING_ENCODING_UTF8 = 0x08000100
WINDOW_KEYS = ("kCGWindowNumber", "kCGWindowOwnerPID", "kCGWindowOwnerName",
               "kCGWindowName", "kCGWindowLayer", "kCGWindowBounds")

_CG = None
_CF = None
_LIBS_TRIED = False


def _frameworks():
    """惰性加载系统框架；任何失败都返回 (None, None)，让上层优雅降级。"""
    global _CG, _CF, _LIBS_TRIED
    if _LIBS_TRIED:
        return _CG, _CF
    _LIBS_TRIED = True
    try:
        cg_path = ctypes.util.find_library("CoreGraphics")
        cf_path = ctypes.util.find_library("CoreFoundation")
        if not cg_path or not cf_path:
            return None, None
        cg = ctypes.cdll.LoadLibrary(cg_path)
        cf = ctypes.cdll.LoadLibrary(cf_path)
        cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
        cg.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
        cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]
        cf.CFArrayGetCount.restype = ctypes.c_int
        cf.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_int]
        cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
        cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        cf.CFDictionaryGetValue.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_uint32]
        cf.CFStringGetCString.restype = ctypes.c_bool
        cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        cf.CFNumberGetValue.restype = ctypes.c_bool
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        _CG, _CF = cg, cf
    except Exception as e:
        print(f"[warn] CoreGraphics 加载失败: {str(e)[:120]}", file=sys.stderr)
        _CG = _CF = None
    return _CG, _CF


def _cf_str(cf, ref):
    if not ref:
        return ""
    try:
        buf = ctypes.create_string_buffer(2048)
        if cf.CFStringGetCString(ref, buf, 2048, K_CF_STRING_ENCODING_UTF8):
            return buf.value.decode("utf-8", "replace")
    except Exception:
        pass
    return ""


def _cf_num(cf, ref, kind):
    if not ref:
        return None
    try:
        val = ctypes.c_double(0) if kind == K_CF_NUMBER_FLOAT64 else ctypes.c_int64(0)
        if cf.CFNumberGetValue(ref, kind, ctypes.byref(val)):
            return val.value
    except Exception:
        pass
    return None


def list_windows():
    """列出屏幕上的普通窗口；解析失败返回空列表，绝不抛异常。"""
    cg, cf = _frameworks()
    if cg is None or cf is None:
        return []
    arr = None
    keys = {}
    try:
        arr = cg.CGWindowListCopyWindowInfo(K_CG_WINDOW_LIST_OPTION_ON_SCREEN_ONLY,
                                            K_CG_NULL_WINDOW_ID)
        if not arr:
            return []
        for name in WINDOW_KEYS:
            keys[name] = cf.CFStringCreateWithCString(
                None, name.encode("utf-8"), K_CF_STRING_ENCODING_UTF8)
        count = max(0, cf.CFArrayGetCount(arr))
        out = []
        for i in range(count):
            d = cf.CFArrayGetValueAtIndex(arr, i)
            if not d:
                continue
            try:
                num = _cf_num(cf, cf.CFDictionaryGetValue(d, keys["kCGWindowNumber"]),
                              K_CF_NUMBER_S_INT64)
                pid = _cf_num(cf, cf.CFDictionaryGetValue(d, keys["kCGWindowOwnerPID"]),
                              K_CF_NUMBER_S_INT64)
                layer = _cf_num(cf, cf.CFDictionaryGetValue(d, keys["kCGWindowLayer"]),
                                K_CF_NUMBER_S_INT64)
                bounds_ref = cf.CFDictionaryGetValue(d, keys["kCGWindowBounds"])
                bounds = {}
                if bounds_ref:
                    for bk in ("X", "Y", "Width", "Height"):
                        bkey = cf.CFStringCreateWithCString(
                            None, bk.encode("utf-8"), K_CF_STRING_ENCODING_UTF8)
                        try:
                            bv = _cf_num(cf, cf.CFDictionaryGetValue(bounds_ref, bkey),
                                         K_CF_NUMBER_FLOAT64)
                        finally:
                            cf.CFRelease(bkey)
                        if bv is not None:
                            bounds[bk] = float(bv)
                out.append({
                    "id": int(num or 0),
                    "pid": int(pid or 0),
                    "owner": _cf_str(cf, cf.CFDictionaryGetValue(d, keys["kCGWindowOwnerName"])),
                    "name": _cf_str(cf, cf.CFDictionaryGetValue(d, keys["kCGWindowName"])),
                    "layer": int(layer or 0),
                    "bounds": bounds,
                })
            except Exception:
                continue
        return out
    except Exception:
        return []
    finally:
        for ref in keys.values():
            try:
                cf.CFRelease(ref)
            except Exception:
                pass
        if arr:
            try:
                cf.CFRelease(arr)
            except Exception:
                pass


def find_window_id(game):
    """按游戏 kind/name 匹配普通窗口（layer==0）；找不到返回 None。

    不激活、不 raise、不改变前后台顺序，只是读取窗口元数据。
    """
    try:
        wins = [w for w in list_windows() if int(w.get("layer") or 0) == 0 and w.get("id")]
    except Exception:
        return None
    if not wins:
        return None

    def text(w):
        return f"{w.get('owner') or ''} {w.get('name') or ''}".lower()

    if str(game.get("kind") or "").lower() == "minecraft":
        matched = [w for w in wins if "minecraft" in text(w)]
    else:
        target = str(game.get("name") or "").strip().lower()
        if not target:
            return None
        matched = [w for w in wins
                   if target in text(w)
                   or (w.get("name") and str(w["name"]).lower() in target)
                   or (w.get("owner") and str(w["owner"]).lower() in target)]

    def score(w):
        t = text(w)
        s = 2 if "minecraft" in str(w.get("name") or "").lower() else (
            1 if "minecraft" in str(w.get("owner") or "").lower() else 0)
        b = w.get("bounds") or {}
        area = float(b.get("Width") or 0) * float(b.get("Height") or 0)
        return (s, area)

    matched.sort(key=score, reverse=True)
    return matched[0]["id"] if matched else None


def screen_size():
    try:
        import tkinter as tk
        r = tk.Tk()
        r.withdraw()
        w, h = r.winfo_screenwidth(), r.winfo_screenheight()
        r.destroy()
        return w, h
    except Exception:
        return 1920, 1080


def _resize_image(path):
    """等比缩放：长边最大 1280，不强制 16:9（避免画面被拉伸）。"""
    subprocess.run(["sips", "-Z", str(SHOT_W), str(path), "--out", str(path)],
                   check=True, capture_output=True)


def image_size(path):
    """读实际像素宽高；解析失败返回 (SHOT_W, SHOT_H) 作为安全兜底。"""
    try:
        p = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", str(path)],
                           check=True, capture_output=True, text=True)
        m_w = re.search(r"pixelWidth:\s*(\d+)", p.stdout)
        m_h = re.search(r"pixelHeight:\s*(\d+)", p.stdout)
        if m_w and m_h:
            w, h = int(m_w.group(1)), int(m_h.group(1))
            if w > 0 and h > 0:
                return w, h
    except Exception as e:
        print(f"[warn] 读取图片尺寸失败: {str(e)[:120]}", flush=True)
    return SHOT_W, SHOT_H


def capture(path):
    """原链路：全屏截图（只服务 input 模式，且仅在显式 fallback 时可达）。"""
    subprocess.run(["screencapture", "-x", str(path)], check=True)
    _resize_image(path)
    return path


def capture_window(window_id, path, allow_fallback=False):
    """按窗口 ID 抓帧（只服务 input 模式）；失败默认返回 None，绝不自动回退全屏。

    allow_fallback 为真时才可能调用 capture()（可能截到用户桌面）。
    """
    if not window_id:
        if not allow_fallback:
            print("[error] 无可用窗口 ID；按默认策略不回退全屏截图，跳过该步", flush=True)
            return None
        print("[warn] 无可用窗口 ID，已显式允许回退全屏截图：可能截到前台用户桌面", flush=True)
        return capture(path)
    try:
        subprocess.run(["screencapture", "-x", "-l", str(window_id), str(path)], check=True)
        _resize_image(path)
        return path
    except Exception as e:
        print(f"[error] 窗口级抓帧失败（windowId={window_id}: {str(e)[:120]}）", flush=True)
        if allow_fallback:
            print("[warn] 已显式允许回退全屏截图：可能截到前台用户桌面", flush=True)
            return capture(path)
        print("[error] 按默认策略不回退全屏截图，跳过该步", flush=True)
        return None


# cliclick 的 kp: 只接受特殊键名；字母与数字必须用 t:<text> 输入，否则会静默失败。
CLICLICK_SPECIAL = {
    "left": "arrow-left", "right": "arrow-right", "up": "arrow-up", "down": "arrow-down",
    "space": "space", "escape": "esc", "esc": "esc", "enter": "return", "return": "return",
    "tab": "tab", "backspace": "delete", "delete": "delete", "command": "cmd", "cmd": "cmd",
    "ctrl": "ctrl", "alt": "alt", "fn": "fn", "shift": "shift",
}
CLICLICK_SPECIAL.update({f"f{i}": f"f{i}" for i in range(1, 17)})


def _run_cliclick(args, dry=False):
    """执行 cliclick 并在失败时显式报错，避免按键被静默吞掉。"""
    if dry:
        return True
    r = subprocess.run(["cliclick"] + list(args), capture_output=True, text=True)
    if r.returncode:
        msg = (r.stderr or r.stdout or "").strip().replace("\n", " ")[:200]
        print(f"[error] cliclick {' '.join(args)} 失败: {msg}", flush=True)
        return False
    return True


def execute(action, cursor, scale, logical, dry=False):
    """原链路的物理键鼠执行：只有 input 模式且显式授权时才会走到这里。

    scale 为 (scale_x, scale_y)，分别按实际截图的宽/高换算，避免拉伸导致坐标偏移。
    """
    m = action.get("mouse") or {}
    dx = int(m.get("dx") or 0)
    dy = int(m.get("dy") or 0)
    scale_x, scale_y = scale
    cx = max(1, min(logical[0] - 1, cursor[0] + int(dx * scale_x)))
    cy = max(1, min(logical[1] - 1, cursor[1] + int(dy * scale_y)))
    calls = []
    if not dry and (dx or dy):
        _run_cliclick([f"m:{cx},{cy}"], dry)
        calls.append({"tool": "mouse_move", "to": [cx, cy]})
    if m.get("wheel"):
        clicks = int(m["wheel"])
        _run_cliclick([f"w:{clicks}"], dry)
        calls.append({"tool": "wheel", "clicks": clicks})
    pressed = []
    for chunk in action.get("keys_33ms", []):
        for k in chunk:
            if k in ("LB", "RB", "MB"):
                btn = {"LB": "left", "RB": "right", "MB": "middle"}[k]
                _run_cliclick([f"c:{btn}"], dry)
                calls.append({"tool": "click", "button": btn})
                continue
            key = KEYMAP.get(k) or KEYMAP.get(k.capitalize())
            if not key:
                continue
            special = CLICLICK_SPECIAL.get(key)
            _run_cliclick([f"kp:{special}" if special else f"t:{key}"], dry)
            pressed.append(k)
            calls.append({"tool": "key", "key": k})
    return [cx, cy], calls, pressed


def _log_row(log, row):
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _base_row(i, shot, r, action):
    """原日志字段，原样保留；新增字段由各模式自行补。"""
    row = {"step": i, "shot": str(shot), "sec": r.get("sec"),
           "provider": r.get("provider"), "parseOk": bool(action),
           "raw": str(r.get("raw", ""))[:400],
           "rawLen": r.get("rawLen"), "attempts": r.get("attempts"),
           "validationIssues": r.get("validationIssues")}
    if action:
        row["modelKeys"] = [k for chunk in action.get("keys_33ms") or [] for k in (chunk if isinstance(chunk,list) else [chunk]) if k]
        row["thought"] = action.get("thought")
        row["mouse"] = action.get("mouse")
    else:
        row["error"] = r.get("parseError") or "无动作"
    return row


def _base_summary(run_id, game, model, a, rows):
    return {
        "runId": run_id, "game": game["name"], "model": model["id"],
        "steps": a.steps,
        "parseOk": sum(1 for x in rows if x["parseOk"]),
        "withKeys": sum(1 for x in rows if x.get("keys") or x.get("modelKeys")),
        "withMouse": sum(1 for x in rows if x.get("mouse") and
                         (x["mouse"].get("dx") or x["mouse"].get("dy"))),
        "parseFail": sum(1 for x in rows if not x["parseOk"]),
        "retries": sum(1 for x in rows if (x.get("attempts") or 1) > 1),
    }


def run_input(game, model, a, window_id, out, log, instruction, run_id):
    """原 input 链路：抓帧（默认不回退全屏）→ 模型 → 仅授权时 cliclick。"""
    observe = a.dry_run or not a.allow_control
    if a.launch and observe:
        print("[safe] 观察模式不会启动游戏（需要 --allow-control）", flush=True)
    if a.launch and not observe:
        print(f"[local] 启动: {localgames.launch(game)}", flush=True)
        time.sleep(max(2.0, a.wait))

    logical = screen_size()
    # 实际坐标倍率在每步抓帧后按图片真实宽高计算（init 时先给等比 1:1 占位）
    scale = (1.0, 1.0)
    cursor = [logical[0] // 2, logical[1] // 2]
    loop = AdaptiveLoop(game, model, instruction, "window")
    rows = []
    print(f"[local] {game['name']}（{game['source']}）· 模型 {model['name']} · {a.steps} 步 · "
          f"{'仅观察（不动键鼠）' if observe else '接管键鼠'}", flush=True)
    if a.allow_fullscreen_fallback:
        print("[warn] 已显式启用全屏回退：无窗口 ID 时会调用 screencapture 全屏截图，"
              "可能截到前台用户桌面！", flush=True)
    if not window_id and not a.allow_fullscreen_fallback:
        print("[hint] 没检测到该游戏的窗口：请先启动游戏并保持窗口打开；"
              "或切到「游戏网页」标签用后台自动玩（不占用桌面）。", flush=True)
    print(f"[local] 屏幕逻辑 {logical[0]}x{logical[1]}，窗口 ID={window_id}，"
          f"全屏回退={'显式允许' if a.allow_fullscreen_fallback else '默认禁止'}，"
          f"{'仅判读：不移动鼠标、不按键' if observe else '真实键鼠：会移动鼠标并按键'}",
          flush=True)

    for i in range(a.steps):
        shot_path = out / f"frame-{i:02d}.png"
        if window_id:
            # 窗口抓帧失败一律不回退：capture_window 默认 allow_fallback=False
            shot = capture_window(window_id, shot_path, allow_fallback=False)
        elif a.allow_fullscreen_fallback:
            shot = capture(shot_path)
        else:
            shot = None
            print("[error] 无可用窗口 ID 且未显式 --allow-fullscreen-fallback；"
                  f"第 {i} 步跳过，不截屏（不会截到用户桌面）", flush=True)
        if not shot:
            row = {"step": i, "shot": None, "parseOk": False, "error": "frameError",
                   "windowId": window_id, "frameError": "窗口抓帧失败或未授权全屏截图"}
            rows.append(row)
            _log_row(log, row)
            continue
        img_w, img_h = image_size(shot)
        scale = (logical[0] / img_w, logical[1] / img_h)
        try:
            decision = loop.observe(shot, {"imageSize":[img_w,img_h], "observeOnly":observe,
                                           "cursor":cursor.copy()}, rows) if window_id else None
            if decision:
                r = models.decide(model, decision.frames, decision.instruction, decision.history, max_tokens=96)
            else:
                r = models.decide(model, [str(shot)], instruction, [], max_tokens=96)
        except Exception as e:
            print(f"[error] 第 {i} 步推理失败: {str(e)[:200]}", flush=True)
            return 1
        # models.decide() 返回的 action 已规范；二次归一化会丢 ollama 的 keys_33ms。
        action = r.get("action")
        row = _base_row(i, shot, r, action)
        row["windowId"] = window_id
        row["imageSize"] = [img_w, img_h]
        if action:
            cursor, calls, pressed = execute(action, cursor, scale, logical, observe)
            row["cursor"] = cursor
            row["keys"] = pressed
            row["calls"] = calls
            print(f"step {i} {r.get('sec')}s img={img_w}x{img_h} scale=({scale[0]:.2f},{scale[1]:.2f}) "
                  f"thought={str(action.get('thought'))[:50]!r} "
                  f"dxdy=({action['mouse']['dx']},{action['mouse']['dy']}) keys={pressed}",
                  flush=True)
        else:
            print(f"step {i} {r.get('sec')}s 无可执行动作: {row['error']}", flush=True)
        rows.append(row)
        if decision:
            row.update(decision.metadata())
            row["commands"] = [] if observe else row.get("calls", [])
        _log_row(log, row)

    summary = _base_summary(run_id, game, model, a, rows)
    summary["dryRun"] = observe
    summary["control"] = not observe
    if rows and not any(r.get("shot") for r in rows):
        # 一步都没抓到时不要以退出码 0 收尾：否则界面会显示绿色「上次成功」，掩盖“游戏没开窗口”
        summary["noWindow"] = True
        print("[error] 未检测到游戏窗口，本局一步都没有执行（退出码 2）。"
              "请先启动游戏并保持窗口打开，或切到「游戏网页」标签。", flush=True)
        print("SUMMARY " + json.dumps(summary, ensure_ascii=False), flush=True)
        print("[done] 退出码 2", flush=True)
        return 2
    print("SUMMARY " + json.dumps(summary, ensure_ascii=False), flush=True)
    print("[done] 退出码 0", flush=True)
    return 0


def decide_with_retry(model, frames, instruction, history, max_tokens=96,
                      attempts=3, sleep=time.sleep, instant=False, *, mode="Adaptive Thinking", timeout=240):
    """只重试当前模型的临时故障。协议错误和参数错误直接上报。"""
    attempts = max(1, attempts)
    options = {"mode": mode, "timeout": timeout}
    if instant and model.get("id") == "mlx:lumine2":
        options.update(mode="Instant", temperature=1.0)
    for i in range(attempts):
        try:
            result = models.decide(model, frames, instruction, history, max_tokens=max_tokens, **options)
            return dict(result, actualModel=model.get("id"), attempts=i + (result.get("attempts") or 1))
        except (ValueError, TypeError):
            raise
        except Exception as exc:
            print(f"[warn] 推理异常（{i + 1}/{attempts}）: {str(exc)[:120]}", flush=True)
            if i + 1 == attempts:
                raise
            sleep(0.6 * (i + 1))


def _has_input(action):
    if not action:
        return False
    mouse = action.get("mouse") or {}
    return any(action.get("keys_33ms") or []) or any(mouse.get(k) for k in ("dx", "dy", "wheel"))


def _mc_dispatch(bridge, policy, action, age_ms, limit_ms, *, collect=None):
    if policy == "observe":
        return [], "observe"
    if policy == "model":
        if age_ms > limit_ms:
            return bridge.pause(), "stale"
        if not _has_input(action):
            return bridge.pause(), "idle"
        if collect:
            return bridge.apply_model(action, collect=collect), "model"
        return bridge.apply_model(action), "model"
    raise ValueError("未知控制方式")


def _run_image_planner(game, model, a, out, log, instruction, run_id):
    """零占用链路：bot 视角离屏渲染 → 模型 → Mineflayer 协议命令。

    全程不截图、不启动/激活客户端、不调用 cliclick、不碰用户桌面。
    """
    print("[safe] Mineflayer 模式不使用物理键鼠", flush=True)
    if getattr(a, "allow_control", False):
        print("[safe] 已忽略 --allow-control（协议控制器无需系统级键鼠）", flush=True)
    if getattr(a, "launch", False):
        print("[safe] 已忽略 --launch：不启动、不激活任何 Minecraft 客户端窗口", flush=True)

    avail = mc_controller.available()
    if not avail.get("ok"):
        print(f"[error] Mineflayer 依赖不可用：{avail.get('hint')}", flush=True)
        return 2
    if not avail.get("offscreenReady", False):
        print("[warn] 当前视觉：状态示意图（不是真实画面）", flush=True)

    bridge = None
    goal = InventoryGoal.parse(re.sub(r"^\[(?:save|resume)=[\w.-]{1,48}\]\s*", "", instruction))
    identity = f"agent-v1.2:{a.mc_host}:{a.mc_port}:{a.mc_username}"
    if a.mc_host in ("localhost","127.0.0.1","::1"):
        import mc_server
        if a.mc_port == mc_server.DEFAULT_PORT:
            world=mc_server.SERVER_DIR/"world"
            try:
                stat=world.stat()
                identity+=f":{stat.st_dev}:{stat.st_ino}"
            except OSError:pass
    if goal:
        identity += f":{goal.item}:{goal.target}"
    loop = AdaptiveLoop(game,model,instruction,"minecraft",identity)
    progress = None

    def checkpoint(state, step):
        inventory = state.get("inventory")
        if isinstance(inventory, dict):
            state = dict(state, inventory=list(inventory.items()))
        value = goal.measure(state)
        loop.planner._save(out / "progress.json", dict(run=run_id, game=game["id"],
            server=identity, goal=instruction, step=step, time=time.time(), **value))
        if value != progress:
            print(f"[验收] {goal.item} {value['observed']}/{goal.target} 剩余 {value['remaining']}", flush=True)
        return value
    rows = []
    commands_sent = 0
    try:
        bridge = mc_controller.start(a.mc_host, a.mc_port, a.mc_username)
        bridge.continuous = model.get("id") == "mlx:lumine2"
        print(f"[自主] {game['name']} · {model['name']} · {a.steps} 步 · 仅执行模型输入",flush=True)
        for i in range(a.steps):
            view = bridge.render_view(out / f"frame-{i:02d}.png")
            state = view.get("state") or {}
            observation = {k:state[k] for k in ("health","food","pos","cursor","selected","inventory","travel","held","timedOut","gameVersion","worldName") if k in state}
            if isinstance(observation.get("inventory"), dict):
                observation["inventory"] = list(observation["inventory"].items())
            observation["view"] = {"offscreen": "第一人称区块渲染", "voxel": "第一人称体素简图"}.get(
                view["mode"], "俯视状态示意图")
            if goal:
                progress = checkpoint(state, i)
                if progress["complete"]:
                    break
                observation["acceptance"] = progress
            observation["orientation"] = [state.get("yaw"),state.get("pitch")]
            decision = loop.observe(view["path"], observation, rows)
            if loop.planner.enabled and not decision.version:
                print("[Qwen] 等待初始任务，本帧不执行任何操作",flush=True)
                time.sleep(5)
                continue
            frames, history = decision.frames, decision.history
            version, plan = decision.version, decision.instruction
            if bridge.continuous:
                plan = decision.control_prompt()
            r = decide_with_retry(model,frames,plan,history,max_tokens=96,instant=True)
            action=r.get("action")
            row=_base_row(i,view["path"],r,action)
            row.update(**decision.metadata(), controller="mineflayer", windowId=None, policy="legacy",
                       viewMode=view["mode"], viewReason=view.get("reason"),
                       modelKeys=row.get("modelKeys",[]),keys_33ms=(action or {}).get("keys_33ms",[]))
            bridge.continuous = bool(bridge.continuous and i+1 < a.steps)
            commands=bridge.apply(action or {"keys_33ms":[]})
            receipt=getattr(bridge,"last_input",{})
            row["controlPrompt"]=plan
            row["inputState"]={k:receipt.get(k,[]) for k in ("held","released","timedOut")}
            if goal:
                result = bridge._request({"type":"state"}, timeout=10)
                progress = checkpoint(result.get("data") or {}, i+1)
                row["acceptanceAfter"] = progress
            row["commands"]=commands
            row["ignored"]=getattr(bridge,"last_input",{}).get("ignored",[])
            row["executor"]=model["id"] if commands else "idle"
            commands_sent+=len(commands)
            print(f"[动作] step={i} v{version} {row['executor']} keys={row['modelKeys']} mouse={row.get('mouse')} ignored={row['ignored']} state={row['inputState']}",flush=True)
            rows.append(row)
            _log_row(log,row)
            if progress and progress["complete"]:
                break

        summary = _base_summary(run_id, game, model, a, rows)
        if goal:
            summary["acceptance"] = progress
            summary["goalStatus"] = "complete" if progress and progress["complete"] else "paused"
        summary["dryRun"] = False
        summary["control"] = False       # 没有系统级键鼠接管
        summary["controller"] = "mineflayer"
        summary["policy"] = "legacy"
        summary["commandsSent"] = commands_sent
        summary["modelSteps"]=commands_sent
        summary["idleSteps"]=len(rows)-commands_sent
        summary["steps"]=len(rows)
        print(f"[执行统计] 模型操作 {commands_sent} 步，空动作 {len(rows)-commands_sent} 步",flush=True)
        summary["viewModes"] = sorted({x.get("viewMode") for x in rows if x.get("viewMode")})
        summary["escapes"] = getattr(bridge, "_escape_count", 0)
        summary["travel"] = round(getattr(bridge, "_travel", 0.0), 2)
        print("SUMMARY " + json.dumps(summary, ensure_ascii=False), flush=True)
        print("[done] 退出码 0", flush=True)
        return 0
    except Exception as e:
        print(f"[error] Mineflayer 链路失败: {str(e)[:300]}", flush=True)
        return 1
    finally:
        if sys.exc_info()[0] is not None or "summary" not in locals():
            partial = _base_summary(run_id,game,model,a,rows)
            partial.update(steps=len(rows), plannedSteps=a.steps, commandsSent=commands_sent,
                           travel=round(getattr(bridge,"_travel",0.0),2), incomplete=True)
            print("SUMMARY "+json.dumps(partial,ensure_ascii=False),flush=True)
        if bridge is not None:
            try:
                bridge.stop()
            except Exception:
                pass


def run_mineflayer(game, model, a, out, log, instruction, run_id):
    """协议 bot 始终独占执行，不启动或操控任何游戏窗口。"""
    policy = "observe" if getattr(a, "dry_run", False) else getattr(a, "mc_policy", "legacy")
    if policy == "legacy" and getattr(a, "mc_planner", "off") == "off":
        return _run_image_planner(game, model, a, out, log, instruction, run_id)
    limit = getattr(a, "mc_max_age_ms", 1000)
    window = getattr(a, "mc_mlx_frames", 1)
    print(f"[safe] Mineflayer 模式 {policy}，忽略系统键鼠与启动窗口参数", flush=True)
    bridge = None
    rows = []
    prev_view = None
    history = []
    pairs = []
    rc, failure = 0, None
    mission = None
    previous_goal = None
    planned = getattr(a, "mc_planner", "off") == "qwen"
    try:
        if planned:
            if policy != "model" or model["id"] != "mlx:lumine2" or model["kind"] != "mlx":
                raise ValueError("千问任务规划只支持 Lumine 2 模型直控")
            mission = mc_tasks.Mission(a, RUNS.parent / "missions", run_id)
        if policy not in ("observe", "model"):
            raise ValueError("未知的 Minecraft 控制方式")
        avail = mc_controller.available()
        if not avail.get("ok"):
            rc = 2
            raise RuntimeError(f"Mineflayer 依赖不可用：{avail.get('hint')}")
        bridge = mc_controller.start(a.mc_host, a.mc_port, a.mc_username)
        print(f"[local] {game['name']} · 模型 {model['name']} · {a.steps} 步", flush=True)
        if mission:
            mission.sync(bridge, bridge.snapshot())
        for i in range(a.steps):
            if mission and not mission.active:
                break
            start = time.monotonic()
            row = {"step": i, "controller": "mineflayer", "policy": policy,
                   "windowId": None, "requestedModel": model["id"], "actualModel": model["id"],
                   "parseOk": False, "commands": []}
            try:
                view = bridge.render_view(out / f"frame-{i:02d}.png")
                shot, kind = view["path"], view["mode"]
                rendered = time.monotonic()
                row.update(shot=str(shot), viewMode=kind, viewReason=view.get("reason"),
                           renderMs=round((rendered - start) * 1000))
                if kind != prev_view:
                    history.clear()
                    pairs.clear()
                    prev_view = kind
                    print(f"[视觉] {kind} {view.get('reason') or ''}", flush=True)
                if policy == "model" and kind not in ("offscreen", "voxel"):
                    row.update(commands=bridge.pause(), decision="blocked")
                    raise RuntimeError("模型直控需要第一人称画面，已停止。可改为只观察。")
                if mission:
                    # A pickup may have arrived while rendering. Never ask for
                    # another dig against an already completed objective.
                    if not mission.refresh(bridge, view["state"]):
                        row.update(decision="goalChanged", mission=mission.summary())
                        continue
                    if mission.recovery == "observe":
                        # Spend one step rechecking state, with no actuator call.
                        pairs.clear()
                        mission.recovery = None
                        mission.sync(bridge, bridge.snapshot())
                        row.update(decision="observe", mission=mission.summary())
                        continue
                    instruction = mission.prompt
                    goal_key = (mission.calls, instruction)
                    if previous_goal != goal_key:
                        pairs.clear()
                        previous_goal = goal_key
                    row.update(missionId=mission.id, planVersion=mission.calls,
                               goalId=mission.current["milestone"], instruction=instruction)
                prompt = mc_guide.view_instruction(instruction, kind, model["kind"])
                frames, past = [shot], history
                if model["kind"] == "mlx":
                    frames = [p[0] for p in pairs] + [shot]
                    past = [p[1] for p in pairs]
                row.update(frameCount=len(frames), historyCount=len(past))
                r = decide_with_retry(model, frames, prompt, past, max_tokens=96,
                                      mode="Instant", attempts=1,
                                      timeout=max(10, limit / 1000) if policy == "model" else 30)
                if r.get("historyReset"):
                    pairs.clear()
                    window = 1
                    print("[warn] 服务不接受多帧，本轮改用单帧", flush=True)
                action = r.get("action")
                row.update(_base_row(i, shot, r, action))
                row.update({k: r[k] for k in ("frameCount", "historyCount", "historyReset",
                                                "inferenceMode", "actualModel") if k in r})
                if mission and (not mission.refresh(bridge, bridge.snapshot())
                                or previous_goal != (mission.calls, mission.prompt)):
                    row.update(decision="goalChanged", mission=mission.summary())
                    pairs.clear()
                    continue
                age = (time.monotonic() - start) * 1000
                row.update(actionAgeMs=round(age), nonEmpty=_has_input(action))
                commands, decision = _mc_dispatch(bridge, policy, action, age, limit,
                                                  collect=mission.collect if mission else None)
                row.update(commands=commands, decision=decision)
                if mission:
                    if decision == "stale":
                        raise RuntimeError("采集动作已过期，已暂停控制。请检查 Lumine 2 推理时延")
                    mission.after_action(bridge, commands)
                    row.update(mission=mission.summary())
                if model["kind"] == "ollama":
                    history = (history + [str(action or "")])[-2:]
                # 只有直控成功的连续原生动作才可与原画面配对。
                raw = r.get("raw")
                if isinstance(raw, str):
                    raw = raw.strip().removesuffix("<|im_end|>").strip()
                if (window > 1 and model["kind"] == "mlx" and decision == "model"
                        and isinstance(raw, str) and raw.startswith("<|action_start|>")
                        and raw.endswith("<|action_end|>")
                        and commands and all(not c.get("result", {}).get("issues") for c in commands)):
                    pairs = (pairs + [(shot, raw)])[-(window - 1):]
                else:
                    pairs.clear()
                print(f"step {i} {row['actualModel']} {kind} {decision} "
                      f"{age:.0f}ms commands={len(commands)}", flush=True)
            except Exception as exc:
                row["error"] = str(exc)[:300]
                raise
            finally:
                row["elapsedMs"] = round((time.monotonic() - start) * 1000)
                rows.append(row)
                _log_row(log, row)
        if mission:
            if mission.active:
                bridge.pause()
                mission.finish("paused", "本段步数已用完，进度已保存，可手动续跑")
            if mission.status != "completed":
                rc, failure = 3, mission.reason
    except mc_tasks.Cancelled:
        rc, failure = 130, "用户已停止任务"
    except Exception as exc:
        rc = rc or 1
        failure = str(exc)[:300]
        print(f"[error] Mineflayer 链路失败: {failure}", flush=True)
    finally:
        if bridge is not None:
            try:
                bridge.stop()
            except Exception as exc:
                rc = rc or 1
                failure = failure or f"关闭 Mineflayer 失败 {exc}"
        if mission and mission.active:
            try:
                mission.finish("cancelled" if rc == 130 else "failed", failure or "任务异常结束")
                if mission.status == "paused":
                    rc = 3
            except OSError:
                print("[error] 无法保存任务记录", flush=True)

    if not rc and policy == "model" and rows and all(row.get("decision") == "stale" for row in rows):
        rc, failure = 1, "所有模型动作均过期，未执行。请用观察模式检查延迟。"
        print(f"[error] {failure}", flush=True)
    summary = _base_summary(run_id, game, model, a, rows)
    if mission:
        summary["mission"] = mission.summary()
    ages = sorted(r["actionAgeMs"] for r in rows if "actionAgeMs" in r)
    summary.update(steps=len(rows), requestedSteps=a.steps, dryRun=policy == "observe",
                   control=False, controller="mineflayer", policy=policy, error=failure,
                   commandsSent=sum(len(x["commands"]) for x in rows),
                   viewModes=sorted({x["viewMode"] for x in rows if x.get("viewMode")}),
                   actualModels=list(dict.fromkeys(x["actualModel"] for x in rows if x.get("provider"))),
                   modelActions=sum(x.get("decision") == "model" for x in rows),
                   nonEmpty=sum(bool(x.get("nonEmpty")) for x in rows),
                   stale=sum(x.get("decision") == "stale" for x in rows),
                   ageP95Ms=ages[(95 * len(ages) - 1) // 100] if ages else None,
                   escapes=getattr(bridge, "_escape_count", 0),
                   travel=round(getattr(bridge, "_travel", 0.0), 2))
    print("SUMMARY " + json.dumps(summary, ensure_ascii=False), flush=True)
    print(f"[done] 退出码 {rc}", flush=True)
    return rc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", required=True, help="本地游戏 id（localgames.py scan 的 id）")
    ap.add_argument("--steps", type=int, default=3)
    ap.add_argument("--model", default=None, help="模型 id；默认用当前选择的模型")
    ap.add_argument("--instruction", default=None)
    ap.add_argument("--launch", action="store_true", help="先启动游戏（界面仅在接管模式下传）")
    ap.add_argument("--wait", type=float, default=10.0, help="启动后等待秒数")
    ap.add_argument("--allow-control", action="store_true",
                    help="显式允许接管键鼠；不传则只观察画面、不操作")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--controller", choices=["input", "mineflayer"], default="input",
                    help="input=原键鼠链路；mineflayer=协议控制（零物理键鼠 + 零桌面占用）")
    ap.add_argument("--window-id", type=int, default=None,
                    help="手动指定窗口 ID（仅 input 链路；不激活窗口）")
    ap.add_argument("--allow-fullscreen-fallback", action="store_true",
                    help="显式允许无窗口 ID 时回退全屏截图（可能截到前台用户桌面）；默认禁止")
    ap.add_argument("--mc-host", default="127.0.0.1")
    ap.add_argument("--mc-port", type=int, default=25565)
    ap.add_argument("--mc-username", default="AutoPlayBot")
    ap.add_argument("--mc-policy", choices=("legacy", "observe", "model"), default="legacy",
                    help="兼容模式沿用原有图像规划。观察不写入。直控仅允许第一人称画面。")
    ap.add_argument("--mc-mlx-frames", type=int, choices=range(1, 5), default=1,
                    help="直控时可选的连续 MLX 帧数，默认兼容单帧服务")
    ap.add_argument("--mc-max-age-ms", type=int, default=1000, help="超过此时限丢弃模型动作")
    ap.add_argument("--mc-planner", choices=("off", "qwen"), default="off")
    ap.add_argument("--mc-goal", choices=("defeat_ender_dragon", "collect_oak"),
                    default="defeat_ender_dragon")
    ap.add_argument("--mc-goal-count", type=int, default=3, help="凑齐的橡木原木总量，1–64")
    ap.add_argument("--mc-resume-id", help="显式续跑上次已暂停的任务")
    ap.add_argument("--mc-no-research", action="store_true", help="禁用千问的官方攻略与版本查询")
    a = ap.parse_args()
    if a.mc_max_age_ms < 1:
        ap.error("--mc-max-age-ms 必须为正整数")
    if a.mc_resume_id and a.mc_planner != "qwen":
        ap.error("仅千问规划可以续跑子目标")
    if a.mc_planner == "qwen":
        if (a.controller != "mineflayer" or not a.target.startswith("minecraft:")
                or a.mc_policy != "model" or a.dry_run or a.steps < 1):
            ap.error("千问规划仅支持 Minecraft 的 Mineflayer 模型直控，步数需大于零")
        if a.instruction:
            ap.error("千问规划使用 --mc-goal，不接受手动动作指令")

    if a.controller == "mineflayer" and a.target.startswith("minecraft:"):
        # 本地服与协议 bot 不需要 .minecraft 或任何已安装的桌面客户端。
        game = {"id": a.target, "name": "Minecraft", "kind": "minecraft"}
    else:
        game = next((g for g in localgames.scan() if g["id"] == a.target), None)
    if not game:
        print(f"[error] 未检测到本地游戏: {a.target}", flush=True)
        return 2
    model = models.get(a.model) if a.model else models.current()
    if not model:
        print("[error] 没有可用模型", flush=True)
        return 2
    if not (model["kind"] == "mlx" or model.get("vision")):
        print(f"[error] {model['name']} 不能看图，无法玩本地游戏", flush=True)
        return 2

    instruction = a.instruction or f"你正在玩 {game['name']}。观察画面，判断当前局面并给出下一步操作。"
    run_id = a.run_id or f"local-{re.sub(r'[^A-Za-z0-9]+', '-', game['id'])}-{int(time.time())}"
    out = RUNS / run_id
    out.mkdir(parents=True, exist_ok=True)
    log = out / "steps.jsonl"

    if a.controller == "mineflayer":
        if a.mc_planner == "qwen":
            def cancel(signum, frame):
                signal.signal(signal.SIGTERM, signal.SIG_IGN)
                signal.signal(signal.SIGINT, signal.SIG_IGN)
                raise mc_tasks.Cancelled()

            signal.signal(signal.SIGTERM, cancel)
            signal.signal(signal.SIGINT, cancel)
        return run_mineflayer(game, model, a, out, log, instruction, run_id)

    # input 链路：只读取窗口元数据；不 open、不 raise、不切前台
    window_id = a.window_id if a.window_id is not None else find_window_id(game)
    return run_input(game, model, a, window_id, out, log, instruction, run_id)


if __name__ == "__main__":
    raise SystemExit(main())
