#!/usr/bin/env python3
"""模型库：扫描本机可用模型 → 选择 → 统一决策接口。

三类来源，界面用同一套结构展示：
  mlx     本地 MLX 权重（Lumine2 · Qwen3.5-9B 视觉），原生输出 6 段动作协议（可直接驱动游戏）
  ollama  Ollama 本地模型；带 vision 的给结构化意图（宿主映射成动作），纯文本的只能看字

CLI（GUI 也走这些命令）：
  python3 models.py list                 # JSON：全部可用模型
  python3 models.py current              # JSON：当前选择
  python3 models.py set <id>             # 切换并落盘
  python3 models.py probe <id>           # 探测可用性（服务/权重）
  python3 models.py ask <id> <图片> "指令"  # 单次决策，返回 thought + action
"""
import argparse
import base64
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

SRC = Path(__file__).resolve().parent          # 脚本所在目录（开发态或 .app bundle 内）
ROOT = Path.home() / ".dsh" / "team-game"      # 数据与引擎固定锚在项目目录，不随 bundle 漂移
APP = ROOT / "app"
LUMINE2 = ROOT / "lumine2"
MODELS_DIR = ROOT / "models"
STATE = APP / ".active-model.json"
OLLAMA = "http://127.0.0.1:11434"
ACT = "http://127.0.0.1:8909/act"

INTENT_PROMPT = (
    "你是游戏操作决策器。看清画面后，只输出一个 JSON 对象，禁止任何解释文字、代码围栏或多余前后缀。\n"
    '唯一格式：{"thought":"一句话说明下一步","mouse":{"dx":0,"dy":0,"wheel":0},"keys":["W"]}\n'
    "规则：dx/dy 是鼠标相对移动像素，范围 -150..150；wheel 是滚轮格数，范围 -10..10；"
    "keys 是接下来 33 毫秒要按的键（字符串数组，不用键盘就给 []）。\n"
    "可用键：W A S D E Q F R 等单个字母、0-9、方向键 Left/Right/Up/Down、"
    "Space Shift Ctrl Alt Esc Enter Tab Backspace，以及鼠标键 LB/RB/MB；其它键一律不要用。\n"
    '示例：{"thought":"向右移动","mouse":{"dx":0,"dy":0,"wheel":0},"keys":["D"]}\n'
    "再次强调：回复必须恰好是一个能被直接解析的 JSON 对象。"
)

# 输出约束常量：供归一化与测试共用，避免提示词与校验漂移
DXDY_LIMIT = 150          # 鼠标相对位移上限（像素）
WHEEL_LIMIT = 10          # 单次滚轮格数上限
NAMED_KEYS = ("Left", "Right", "Up", "Down", "Space", "Shift", "Ctrl", "Alt",
              "Cmd", "Esc", "Escape", "Enter", "Return", "Tab", "Backspace")
MOUSE_KEYS = ("LB", "RB", "MB")   # 鼠标按键，由执行层转成 cliclick 点击


def http_json(url, payload=None, timeout=8):
    data = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


# ---------------------------------------------------------------- 扫描
def ollama_models():
    try:
        d = http_json(f"{OLLAMA}/api/tags", timeout=2)
    except Exception:
        return []
    out = []
    for m in d.get("models", []):
        caps = m.get("capabilities") or []
        if "embedding" in caps:
            continue
        det = m.get("details") or {}
        vision = "vision" in caps
        out.append({
            "id": f"ollama:{m['name']}",
            "name": m["name"],
            "source": "Ollama",
            "kind": "ollama",
            "params": det.get("parameter_size", "?"),
            "quant": det.get("quantization_level", ""),
            "sizeGB": round(m.get("size", 0) / 1e9, 1),
            "vision": vision,
            "drive": "intent" if vision else "none",
            "ready": True,
            "note": "看画面给意图（宿主转动作）" if vision else "纯文本，不能看图",
        })
    return out


def _mlx_weights(path):
    idx = path / "model.safetensors.index.json"
    if idx.exists():
        try:
            return sorted(set(json.loads(idx.read_text())["weight_map"].values()))
        except Exception:
            return []
    return sorted(p.name for p in path.glob("*.safetensors"))


def mlx_models():
    cands = [("lumine2", LUMINE2)]
    if MODELS_DIR.exists():
        for p in sorted(MODELS_DIR.iterdir()):
            if p.is_dir() and (p / "config.json").exists():
                cands.append((p.name, p))
    out = []
    for mid, path in cands:
        cfg_p = path / "config.json"
        if not cfg_p.exists():
            continue
        try:
            cfg = json.loads(cfg_p.read_text())
        except Exception:
            continue
        shards = _mlx_weights(path)
        missing = [s for s in shards if not (path / s).is_file() or not (path / s).stat().st_size]
        ready = bool(shards) and not missing
        size = sum((path / s).stat().st_size for s in shards if (path / s).exists())
        vision = cfg.get("image_token_id") is not None or "vision_config" in cfg
        arch = (cfg.get("architectures") or ["?"])[0]
        is_lumine = mid == "lumine2"
        out.append({
            "id": f"mlx:{mid}",
            "name": "Lumine2 · Qwen3.5-9B" if is_lumine else mid,
            "source": "MLX 本地",
            "kind": "mlx",
            "path": str(path),
            "params": "9B" if is_lumine else arch,
            "quant": cfg.get("dtype", ""),
            "sizeGB": round(size / 1e9, 1),
            "vision": vision,
            "drive": "native",
            "ready": ready,
            "note": "原生动作协议" if ready else (f"权重缺失 {len(missing)} 个分片" if shards else "找不到有效的权重分片或索引"),
        })
    return out


def list_models():
    return mlx_models() + ollama_models()


def get(cid):
    return next((m for m in list_models() if m["id"] == cid), None)


def current():
    saved = None
    if STATE.exists():
        try:
            saved = json.loads(STATE.read_text()).get("id")
        except Exception:
            saved = None
    if saved:
        m = get(saved)
        if m:
            return m
    models = list_models()
    for m in models:
        if m["kind"] == "mlx" and m.get("ready"):
            return m
    return models[0] if models else None


def set_current(cid):
    m = get(cid)
    if not m:
        raise SystemExit(f"未知模型: {cid}")
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({"id": cid}, ensure_ascii=False, indent=2))
    return m


def probe(cid):
    m = get(cid)
    if not m:
        return {"id": cid, "ok": False, "error": "未知模型"}
    if m["kind"] == "mlx":
        try:
            h = http_json("http://127.0.0.1:8909/", timeout=2)
            return {"id": cid, "ok": bool(h.get("loaded")), "detail": h,
                    "hint": "服务在跑但未加载权重" if not h.get("loaded") else "已加载"}
        except Exception:
            return {"id": cid, "ok": False, "hint": "推理服务未启动（点「启动模型」）"}
    if m["kind"] == "ollama":
        try:
            h = http_json(f"{OLLAMA}/api/tags", timeout=2)
            names = [x["name"] for x in h.get("models", [])]
            return {"id": cid, "ok": m["name"] in names, "hint": "Ollama 在线"}
        except Exception:
            return {"id": cid, "ok": False, "hint": "Ollama 未运行"}
    return {"id": cid, "ok": False}


# ---------------------------------------------------------------- 决策
def _canon_key(k):
    """把单个键 token 规范到执行层 KEYMAP 可识别的形式；不在白名单返回 None。"""
    s = str(k).strip()
    if not s:
        return None
    if s.upper() in MOUSE_KEYS:          # LB/RB/MB 大小写不敏感
        return s.upper()
    if len(s) == 1 and (s.isalpha() or s.isdigit()):
        return s.lower()                 # 单个字母/数字统一小写
    for name in NAMED_KEYS:              # 具名键大小写不敏感
        if s.lower() == name.lower():
            return name
    return None


def _norm_intent_detailed(obj):
    """把模型 JSON 意图规范成动作结构，并给出校验说明。

    返回 (action|None, issues:list[str])。只有含动作字段的 dict 才被接受，
    普通 JSON/纯文本一律返回 None，避免误判成动作。归一化是幂等的：
    把本函数的输出再喂回来不会丢 keys_33ms（杜绝历史二次归一化 bug）。
    """
    issues = []
    if not isinstance(obj, dict):
        return None, ["顶层不是 JSON 对象"]
    if not any(k in obj for k in ("mouse", "keys", "key", "keys_33ms")):
        return None, ["缺少 mouse/keys/keys_33ms 动作字段"]

    def as_int(v, lo, hi, label):
        try:
            n = int(float(v))
        except Exception:
            issues.append(f"{label} 非数字，按 0 处理")
            return 0
        if n < lo or n > hi:
            issues.append(f"{label}={n} 越界，收敛到 [{lo},{hi}]")
        return max(lo, min(hi, n))

    mouse = obj.get("mouse")
    if not isinstance(mouse, dict):
        if mouse is not None:
            issues.append("mouse 非对象，按全 0 处理")
        mouse = {}
    mx = as_int(mouse.get("dx", 0), -DXDY_LIMIT, DXDY_LIMIT, "dx")
    my = as_int(mouse.get("dy", 0), -DXDY_LIMIT, DXDY_LIMIT, "dy")
    mw = as_int(mouse.get("wheel", 0), -WHEEL_LIMIT, WHEEL_LIMIT, "wheel")

    raw_keys = obj.get("keys", obj.get("key"))
    if raw_keys is None and isinstance(obj.get("keys_33ms"), list):
        # 兼容嵌套输入（含被二次归一化的场景）：摊平后重新校验
        raw_keys = [k for chunk in obj["keys_33ms"] if isinstance(chunk, list) for k in chunk]
    if isinstance(raw_keys, str):
        raw_keys = re.split(r"[\s,+]+", raw_keys.strip())
    if not isinstance(raw_keys, list):
        if raw_keys is not None:
            issues.append("keys 非数组，忽略")
        raw_keys = []

    canon = []
    for k in raw_keys[:8]:
        ck = _canon_key(k)
        if ck is None:
            issues.append(f"过滤非法按键 {str(k)[:16]!r}")
            continue
        canon.append(ck)
    slices = [[k] for k in canon[:6]] if canon else []   # 空序列不臆造按键

    thought = re.sub(r"\s+", " ", str(obj.get("thought", "") or ""))[:200]
    return {
        "thought": thought.strip(),
        "mouse": {"dx": mx, "dy": my, "wheel": mw},
        "keys_33ms": slices,
    }, issues


def _norm_intent(obj):
    """_norm_intent_detailed 的薄封装，保持旧调用签名（返回 action|None）。"""
    action, _ = _norm_intent_detailed(obj)
    return action


def _strip_trailing_commas(s):
    return re.sub(r",\s*([}\]])", r"\1", s)


def _brace_fragments(txt):
    """扫描文本里所有顶层平衡的 {...} 片段，忽略字符串内的花括号。"""
    frags = []
    depth, start = 0, -1
    in_str, esc = False, False
    for i, ch in enumerate(txt):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth > 0:
            depth -= 1
            if depth == 0 and start >= 0:
                frags.append(txt[start:i + 1])
                start = -1
    return frags


def _action_score(obj):
    """候选 JSON 越像动作结构分越高；非 dict 记 -1。"""
    if not isinstance(obj, dict):
        return -1
    score = 0
    if isinstance(obj.get("mouse"), dict):
        score += 4
    if any(k in obj for k in ("keys", "key", "keys_33ms")):
        score += 3
    if "thought" in obj:
        score += 1
    return score


def _parse_json(raw):
    """稳健提取动作 JSON：支持围栏、前后解释文字、尾随逗号、多段候选取最像动作者。"""
    txt = (raw or "").strip()
    if not txt:
        return None

    def try_parse(s):
        if not s:
            return None
        try:
            return json.loads(s)
        except Exception:
            pass
        try:
            return json.loads(_strip_trailing_commas(s))
        except Exception:
            return None

    obj = try_parse(txt)                       # 整段就是一个 JSON 对象
    if obj is not None:
        return obj if _action_score(obj) > 0 else None   # 合法但非动作结构也拒绝
    cands = []
    for block in re.findall(r"```(?:json)?\s*(.*?)```", txt, re.S):   # markdown 围栏
        obj = try_parse(block.strip())
        if obj is not None:
            cands.append(obj)
    for frag in _brace_fragments(txt):         # 夹在解释文字里的平衡花括号
        obj = try_parse(frag)
        if obj is not None:
            cands.append(obj)
    if not cands:
        return None
    best = max(cands, key=_action_score)
    return best if _action_score(best) > 0 else None   # 普通文本/无动作字段一律拒绝


class MlxProtocolError(ValueError):
    """请求内容不兼容，原样重试或自动换模型都会掩盖原因。"""


def decide_mlx(frames, instruction, history=None, max_tokens=96, mode="Adaptive Thinking", timeout=240, temperature=0.0, *, endpoint=None):
    # /act 中一条历史对应相邻两帧之间的一次实际操作。单帧不能附带之前的动作。
    paths = [str(f) for f in frames]
    past = list(history or [])[:max(0, len(paths) - 1)]
    if len(paths) > 1 and len(past) != len(paths) - 1:
        raise MlxProtocolError("MLX 多帧请求必须包含 N 帧和 N-1 条历史动作")
    payload = {"frames": paths, "instruction": instruction, "history": past,
               "maxTokens": max_tokens, "mode": mode}
    if temperature:
        payload["temperature"] = temperature
    t0 = time.monotonic()
    reset = False
    try:
        d = http_json(endpoint or ACT, payload, timeout=timeout)
    except urllib.error.HTTPError as exc:
        with exc:
            detail = exc.read(1024).decode("utf-8", "replace")
        if "history/frames mismatch" in detail.lower() and past:
            # 旧服务仅支持单帧。清空此次上下文并重试一次，不让同一错误循环出现。
            payload = dict(payload, frames=paths[-1:], history=[])
            reset = True
            try:
                d = http_json(endpoint or ACT, payload, timeout=timeout)
            except urllib.error.HTTPError as second:
                second.close()
                raise MlxProtocolError("MLX 重置为单帧后仍返回 HTTP %s" % second.code) from second
        elif "history/frames mismatch" in detail.lower() or exc.code in (400, 404, 422):
            raise MlxProtocolError("MLX /act HTTP %s %s" % (exc.code, detail[:200])) from exc
        else:
            raise
    if not isinstance(d, dict) or d.get("ok") is False:
        raise MlxProtocolError("MLX /act 返回错误 " + str(d.get("error") if isinstance(d, dict) else type(d))[:150])
    d.update(frameCount=len(payload["frames"]), historyCount=len(payload["history"]),
             historyReset=reset, inferenceMode=d.get("mode") or mode)
    # 轻量补齐：不改原生 action 语义，仅保证执行层读取的字段一定存在
    action = d.get("action")
    if action is not None and not isinstance(action, dict):
        raise MlxProtocolError("MLX /act 的 action 必须是对象或空值")
    if isinstance(action, dict):
        mouse = action.get("mouse")
        if not isinstance(mouse, dict):
            action["mouse"] = {"dx": 0, "dy": 0, "wheel": 0}
        else:
            for k in ("dx", "dy", "wheel"):
                mouse.setdefault(k, 0)
        action.setdefault("keys_33ms", [])
    d["sec"] = round(time.monotonic() - t0, 2)
    d["provider"] = "mlx"
    d.setdefault("parseError", None if isinstance(action, dict) else "原生协议未返回 action 对象")
    d.setdefault("attempts", 2 if reset else 1)
    return d


def _ollama_payload(model, imgs, system, user, max_tokens):
    return {
        "model": model["name"], "stream": False, "format": "json",
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user, "images": imgs},
        ],
        "options": {"temperature": 0, "num_predict": max_tokens},
    }


def decide_ollama(model, frames, instruction, history=None, max_tokens=256, timeout=240):
    imgs = [base64.b64encode(Path(f).read_bytes()).decode() for f in list(frames)[-2:]]
    ctx = ""
    if history:
        ctx = "\n最近动作：" + " | ".join(str(h)[:120] for h in history[-2:])
    base_user = instruction + ctx
    t0 = time.time()
    raw, action, parse_error, issues, attempts = "", None, None, [], 0
    # 仅在解析/校验失败时追加一次带纠错说明的重试，最多两次请求
    for attempt in range(2):
        attempts = attempt + 1
        user = base_user
        if attempt and parse_error:
            user += ("\n【纠错】上次输出无法转成合法动作：" + parse_error +
                     "。请严格只输出一个符合格式的 JSON 对象，不要解释文字或代码围栏。")
        payload = _ollama_payload(model, imgs, INTENT_PROMPT, user, max_tokens)
        d = http_json(f"{OLLAMA}/api/chat", payload, timeout=timeout)
        raw = (d.get("message") or {}).get("content", "") or ""
        obj = _parse_json(raw)
        if obj is None:
            parse_error, issues = "无法解析为 JSON 动作对象", []
            continue
        action, issues = _norm_intent_detailed(obj)
        if action is None:
            parse_error = "动作结构不合法：" + ("；".join(issues[:3]) or "缺少动作字段")
            continue
        parse_error = None
        break
    return {"ok": True, "provider": "ollama", "model": model["name"], "raw": raw,
            "rawLen": len(raw), "action": action, "parseError": parse_error,
            "attempts": attempts, "validationIssues": issues,
            "sec": round(time.time() - t0, 2)}


def decide(model, frames, instruction, history=None, max_tokens=96, mode="Adaptive Thinking", temperature=0.0, timeout=240):
    if model is None:
        raise ValueError("没有可用模型")
    if model["kind"] == "mlx":
        return decide_mlx(frames, instruction, history, max_tokens, mode, timeout=timeout, temperature=temperature)
    if model["kind"] == "ollama" and model.get("vision"):
        return decide_ollama(model, frames, instruction, history, max_tokens=max(max_tokens, 256), timeout=timeout)
    raise ValueError(f"{model['name']} 不能看图，无法参与游戏决策")


# ---------------------------------------------------------------- CLI
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["list", "current", "set", "probe", "ask"])
    ap.add_argument("args", nargs="*")
    a = ap.parse_args()
    if a.action == "list":
        print(json.dumps(list_models(), ensure_ascii=False))
        return 0
    if a.action == "current":
        m = current()
        print(json.dumps(m, ensure_ascii=False))
        return 0 if m else 1
    if a.action == "set":
        if not a.args:
            raise SystemExit("用法: models.py set <id>")
        print(json.dumps(set_current(a.args[0]), ensure_ascii=False))
        return 0
    if a.action == "probe":
        cid = a.args[0] if a.args else (current() or {}).get("id")
        print(json.dumps(probe(cid), ensure_ascii=False))
        return 0
    if a.action == "ask":
        if len(a.args) < 2:
            raise SystemExit("用法: models.py ask <id> <图片> <指令>")
        m = get(a.args[0])
        r = decide(m, [a.args[1]], a.args[2])
        print(json.dumps(r, ensure_ascii=False))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
