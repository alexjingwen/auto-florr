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


def _front_target(window_id):
    """记录最前方普通窗口的身份和逻辑坐标，无法核实时禁止发送输入。"""
    if not window_id:
        return None
    front = next((w for w in list_windows() if w.get("layer") == 0), None)
    if not front or front.get("id") != window_id or not front.get("pid"):
        return None
    try:
        x, y, width, height = (int(front["bounds"][k]) for k in ("X", "Y", "Width", "Height"))
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    if width > 1 and height > 1:
        return window_id, front["pid"], x, y, width, height
    return None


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


def execute(action, cursor, scale, logical, dry=False, target=None):
    """原链路的物理键鼠执行：只有 input 模式且显式授权时才会走到这里。

    scale 为 (scale_x, scale_y)，分别按实际截图的宽/高换算，避免拉伸导致坐标偏移。
    """
    def send(command):
        if dry:
            return True
        if not target or _front_target(target[0]) != target:
            print("[safe] 目标窗口不在前台或已变化，跳过剩余输入", flush=True)
            return False
        return _run_cliclick([command])

    m = action.get("mouse") or {}
    dx = int(m.get("dx") or 0)
    dy = int(m.get("dy") or 0)
    scale_x, scale_y = scale
    cx = max(1, min(logical[0] - 1, cursor[0] + int(dx * scale_x)))
    cy = max(1, min(logical[1] - 1, cursor[1] + int(dy * scale_y)))
    # 光标状态使用窗口内坐标，只有发给 cliclick 时才转换为桌面绝对坐标。
    x, y = target[2:4] if target else (0, 0)
    point = [x + cx, y + cy]
    coords = ",".join(f"={n}" if n < 0 else str(n) for n in point)
    calls, pressed = [], []
    if not dry and (dx or dy):
        if not send(f"m:{coords}"):
            return cursor, calls, pressed
        calls.append({"tool": "mouse_move", "to": point})
    if m.get("wheel"):
        if dry:
            calls.append({"tool": "wheel", "clicks": int(m["wheel"])})
        else:
            print("[warn] cliclick 不支持滚轮，已跳过", flush=True)
    for chunk in action.get("keys_33ms", []):
        for k in chunk:
            if k in ("LB", "RB", "MB"):
                btn = {"LB": "left", "RB": "right", "MB": "middle"}[k]
                if not dry and k == "MB":
                    print("[warn] cliclick 不支持中键，已跳过", flush=True)
                    continue
                if not send(f"{'rc' if k == 'RB' else 'c'}:{coords}"):
                    return [cx, cy], calls, pressed
                calls.append({"tool": "click", "button": btn})
                continue
            key = KEYMAP.get(k) or KEYMAP.get(k.capitalize())
            if not key:
                continue
            special = CLICLICK_SPECIAL.get(key)
            if not send(f"kp:{special}" if special else f"t:{key}"):
                return [cx, cy], calls, pressed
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
    if window_id is None:
        window_id = find_window_id(game)

    logical = screen_size() if observe else (SHOT_W, SHOT_H)
    previous_target = None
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
    print(f"[local] 窗口 ID={window_id}，"
          f"全屏回退={'显式允许' if a.allow_fullscreen_fallback else '默认禁止'}，"
          f"{'仅判读：不移动鼠标、不按键' if observe else '真实键鼠：会移动鼠标并按键'}",
          flush=True)

    for i in range(a.steps):
        target = None if observe else _front_target(window_id)
        if target and target != previous_target:
            logical = target[4:]
            cursor = [logical[0] // 2, logical[1] // 2]
        previous_target = target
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
        if action and not observe and not target:
            row.update(error="targetNotForeground", calls=[], keys=[])
            print(f"[safe] 第 {i} 步未确认目标窗口在前台，跳过输入", flush=True)
        elif action:
            cursor, calls, pressed = execute(action, cursor, scale, logical, observe, target)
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
                      attempts=3, sleep=time.sleep, instant=False):
    """只重试当前模型，不切换决策来源。"""
    use = model
    last_err = None
    for i in range(max(1, attempts)):
        try:
            return models.decide(use, frames, instruction, history, max_tokens=max_tokens,
                                 **({"mode":"Instant","temperature":1.0} if instant and use.get("id")=="mlx:lumine2" else {}))
        except Exception as e:
            last_err = e
            print(f"[warn] 推理异常（{i + 1}/{attempts}）: {str(e)[:120]}", flush=True)
            if i + 1 < attempts:
                sleep(0.6 * (i + 1))
    raise last_err


def run_mineflayer(game, model, a, out, log, instruction, run_id):
    """零占用链路：bot 视角离屏渲染 → 模型 → Mineflayer 协议命令。

    全程不截图、不启动/激活客户端、不调用 cliclick、不碰用户桌面。
    """
    observe = bool(getattr(a, "dry_run", False))
    print("[safe] Mineflayer 模式不使用物理键鼠", flush=True)
    if observe:
        print("[safe] 仅观察与推理，仍会连接服务器，不发送游戏操作", flush=True)
    if a.allow_control:
        print("[safe] 已忽略 --allow-control（协议控制器无需系统级键鼠）", flush=True)
    if a.launch:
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
    if observe:
        # Keep dry-run planning separate from the live world's checkpoints.
        identity += ":observe"
    loop = AdaptiveLoop(game,model,instruction,"minecraft",identity)
    progress = None

    def checkpoint(state, step):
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
        policy = "仅观察" if observe else "仅执行模型输入"
        print(f"[自主] {game['name']} · {model['name']} · {a.steps} 步 · {policy}",flush=True)
        for i in range(a.steps):
            view = bridge.render_view(out / f"frame-{i:02d}.png")
            state = view.get("state") or {}
            observation = {k:state[k] for k in ("health","food","pos","cursor","selected","inventory","travel","held","timedOut","gameVersion","worldName") if k in state}
            observation["view"] = "第一人称区块渲染" if view["mode"] == "offscreen" else "俯视状态示意图"
            if goal:
                progress = checkpoint(state, i)
                if progress["complete"]:
                    break
                observation["acceptance"] = progress
            observation["orientation"] = [state.get("yaw"),state.get("pitch")]
            observation["observeOnly"] = observe
            decision = loop.observe(view["path"], observation, [] if observe else rows)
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
            row.update(**decision.metadata(), controller="mineflayer", windowId=None,
                       viewMode=view["mode"], viewReason=view.get("reason"),
                       modelKeys=row.get("modelKeys",[]),keys_33ms=(action or {}).get("keys_33ms",[]))
            bridge.continuous = bool(bridge.continuous and i+1 < a.steps)
            # Even an empty input packet changes held keys. In observation mode
            # never dispatch it or attribute an earlier receipt to this frame.
            commands=[] if observe else bridge.apply(action or {"keys_33ms":[]})
            receipt={} if observe else getattr(bridge,"last_input",{})
            row["controlPrompt"]=plan
            row["inputState"]={k:receipt.get(k,[]) for k in ("held","released","timedOut")}
            if goal and not observe:
                result = bridge._request({"type":"state"}, timeout=10)
                progress = checkpoint(result.get("data") or {}, i+1)
                row["acceptanceAfter"] = progress
            row["commands"]=commands
            row["ignored"]=receipt.get("ignored",[])
            row["executor"]="observe" if observe else (model["id"] if commands else "idle")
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
        summary["dryRun"] = observe
        summary["control"] = False       # 没有系统级键鼠接管
        summary["controller"] = "mineflayer"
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
                           dryRun=observe, control=False, controller="mineflayer",
                           travel=round(getattr(bridge,"_travel",0.0),2), incomplete=True)
            print("SUMMARY "+json.dumps(partial,ensure_ascii=False),flush=True)
        if bridge is not None:
            try:
                bridge.stop()
            except Exception:
                pass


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
    ap.add_argument("--dry-run", action="store_true", help="只观察与推理。Mineflayer 仍连接服务器，不发送游戏操作")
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
    a = ap.parse_args()

    games = localgames.scan()
    game = next((g for g in games if g["id"] == a.target), None)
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
        return run_mineflayer(game, model, a, out, log, instruction, run_id)

    return run_input(game, model, a, a.window_id, out, log, instruction, run_id)


if __name__ == "__main__":
    raise SystemExit(main())
