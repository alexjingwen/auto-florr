"""独立核对页面接收到的事件。传输正确和模型选对动作分别计分。"""

import hashlib
import json
from collections import Counter
from run import HERE, menu_cases, native_cases, transport_cases, team_vision


def signals(row):
    events = row["receipt"]["events"]
    downs = []
    held = {}
    durations = {}
    together = []
    wheels = []
    moves = []
    dragged = set()
    for e in events:
        k = e.get("key")
        if e["name"] == "wheel":
            wheels.append(k)
        elif e["name"] == "mousemove":
            moves.append((e["x"], e["y"]))
            dragged.update(set(held) & {"LB", "MB", "RB"})
        elif e["name"] in ("mousedown", "keydown"):
            if k in held:
                return None
            held[k] = e["t"]
            downs.append(k)
            together.append(set(held))
        elif e["name"] in ("mouseup", "keyup"):
            if k not in held:
                return None
            durations[k] = max(durations.get(k, 0), e["t"] - held.pop(k))
            if held:
                together.append(set(held))
        else:
            return None
    if held:
        return None
    return downs, durations, together, wheels, moves, dragged


def score(row, mode):
    if row["status"] != "valid" or row["cmd"] is None:
        return "invalid"
    s = signals(row)
    if s is None:
        return "unbalanced"
    downs, durations, together, wheels, moves, dragged = s
    ex = row["scenario"]
    cmd = row["cmd"]
    scene = ex["scene"]
    moving = bool(cmd["dx"] or cmd["dy"])
    wants_wheel = (cmd.get("wheel", 0) > 0) - (cmd.get("wheel", 0) < 0)
    if wheels != ([wants_wheel] if wants_wheel else []):
        return "wheel_receipt"
    if moving and not moves:
        return "move_receipt"
    if mode == "transport":
        if cmd != ex["cmd"]:
            return "changed_packet"
        expected = []
        prev = []
        for piece in cmd["keys"]:
            expected.extend(k for k in piece if k not in prev)
            if piece and set(piece) not in together:
                return "chord_receipt"
            prev = piece
        if downs != expected:
            return "key_receipt"
        if scene.startswith("drag_") and scene[5:] not in dragged:
            return "drag_receipt"
        if scene.startswith("hold_") or scene == "continuous":
            if durations[expected[0]] < 150:
                return "hold_duration"
        if scene.startswith("click_") and dragged:
            return "unexpected_drag"
        return "ok"
    expected = ex["expected"]
    inactive = not downs and not moving and not wheels
    if not expected and scene not in ("aim", "camera", "scroll"):
        return "ok" if inactive and not moves else "unwanted_action"
    if inactive:
        return "idle"
    if Counter(downs) != Counter(expected):
        return "wrong_keys"
    if len(set(expected)) > 1 and set(expected) not in together:
        return "not_simultaneous"
    if scene == "scroll":
        direction = 1 if ex["icon"] == "↑" else -1
        return (
            "ok"
            if wheels == [direction] and abs(cmd["wheel"]) == 1 and not moving
            else "wrong_wheel"
        )
    if wheels:
        return "extra_wheel"
    if scene in ("move", "mine", "block", "sprint"):
        if min(durations[k] for k in expected) < 100:
            return "short_hold"
    if scene == "camera":
        sign = -1 if ex["icon"] == "←" else 1
        return "ok" if cmd["dx"] * sign > abs(cmd["dy"]) else "direction"
    if scene == "drag":
        return (
            "ok"
            if "LB" in dragged and row["receipt"]["grab"] and row["receipt"]["drop"]
            else "drag_miss"
        )
    if scene == "aim":
        return "ok" if row["receipt"]["aimed"] else "aim_miss"
    if scene in ("target", "menu"):
        return "ok" if row["receipt"]["inside"] and not dragged else "click_miss"
    if moving:
        return "unwanted_motion"
    return "ok"


def recorded(tag, mode, rounds=4):
    path = HERE / "records" / tag / "events.jsonl"
    if not path.exists():
        return
    rows = list(map(json.loads, path.read_text().splitlines()))
    plan = list(
        transport_cases()
        if mode == "transport"
        else menu_cases()
        if mode in ("menus", "glyph")
        else native_cases(rounds)
    )
    if [r["scenario"] for r in rows] != plan:
        raise ValueError("incomplete or changed plan: " + tag)
    for i, r in enumerate(rows):
        scenario = r["scenario"]
        key = scenario["scene"]
        status = score(r, mode)
        source = f"records/{tag}/events.jsonl"
        extra = {}
        detail = dict(
            model="Glyph32-wide"
            if mode == "glyph"
            else "Lumine2-Instant"
            if mode != "transport"
            else "gameInput",
            reason=status,
            receipt=source,
            index=i,
            ms=r["ms"],
            packet=r["cmd"],
            case=scenario,
            training_overlap="excluded",
        )
        detail["events"] = [
            {k: e.get(k) for k in ("name", "key", "t")} for e in r["receipt"]["events"]
        ]
        if mode != "transport":
            detail["requires_action"] = bool(scenario["expected"]) or key in (
                "aim",
                "camera",
                "scroll",
            )
            detail["receipt_summary"] = {
                k: v for k, v in r["receipt"].items() if k != "events"
            }
            source = f"records/{tag}/{i}.png"
            extra["digest"] = hashlib.sha256((HERE / source).read_bytes()).hexdigest()
        yield dict(
            id=f"{mode}-{scenario['seed']}",
            domain=mode,
            scenario=key,
            kind="browser" if mode != "transport" else "transport",
            source=source,
            outcome="pass" if status == "ok" else "fail",
            detail=detail,
            **extra,
        )


def rejected():
    tests = [
        ("bad_key", [["w", "badkey"]], {}),
        ("bad_chord", [["Shift", "Escape"]], {}),
        ("tab_wheel", [["Tab"]], {"wheel": 1}),
        ("tab_follow", [["Tab"], ["LB"]], {}),
        ("too_long", [[]] * 7, {}),
        ("overflow", [], {"dx": 10001}),
        ("bad_type", [], {"dy": False}),
        ("bad_wheel", [], {"wheel": 121}),
        ("ctrl_chord", [["Ctrl", "w"]], {}),
        ("non_ascii", [["ｅ"]], {}),
    ]
    for name, keys, mouse in tests:
        request = dict(mouse=mouse, keys_33ms=keys)
        ok = team_vision.packet(request) is None
        yield dict(
            id="reject-" + name,
            domain="validation",
            scenario=name,
            kind="protocol",
            source="actions.py",
            outcome="pass" if ok else "fail",
            detail=dict(request=request, expected="reject"),
        )


def collect():
    yield from recorded("keys", "transport")
    yield from recorded("native", "native")
    yield from recorded("menus", "menus")
    yield from recorded("glyph", "glyph")
    yield from rejected()
