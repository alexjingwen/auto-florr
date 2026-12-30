"""Re-read visible slots before each model action, and confirm the delta afterward."""

from pathlib import Path
import cv2
import json
import florr_status
from growth50 import read_ui, digest, invoke, pointer, record, risk, navigate
from trial50 import settings
from equip50 import idle
from coach51 import observed, details
from checkitem51 import receipt
from identity51 import read_title, agrees
from build51 import compare, proposal, critique
from cooperate49 import verify


def safe(live, k, p, cfg, expected):
    if (
        live.cancel.is_set()
        or settings() != cfg
        or florr_status.classify(str(p)) != "playing"
    ):
        return None
    now = read_ui(p)
    if now.get("main") != expected or risk(live, k, cv2.imread(p)):
        return None
    return now


def gesture(cmd, drag):
    if not cmd or cmd.get("wheel") or not (cmd["dx"] or cmd["dy"]):
        return False
    return cmd["keys"] == [["LB"]] * 6 if drag else not any(cmd["keys"])


def apply(live, k, path, im, obs, capture, move, cfg):
    if cfg.get("step") != "apply":
        return idle(live, cfg, "未知配装目标")
    if live.__dict__.get("trial_id") != cfg["trial"]:
        live.trial_id = cfg["trial"]
        live.tries50 = 0
    if obs.get("panel") != "inventory":
        if live.tries50 >= 3:
            return idle(live, cfg, "没有确认背包")
        live.tries50 += 1
        return navigate(
            live,
            k,
            path,
            im,
            obs,
            capture,
            move,
            cfg,
            "仅查看背包内的可用装备" if not obs.get("panel") else "收起当前面板",
        )
    folder = Path(cfg["dir"])
    history = folder / "observations.json"
    expected = obs.get("main")
    if not expected or "?" in expected or risk(live, k, im):
        return idle(live, cfg, "主栏不清晰或现场有威胁")
    live.phase = "Qwen 评估整套配装"
    plan = compare(
        path, obs, folder, json.loads(history.read_text()) if history.exists() else []
    )
    seq = proposal(obs, plan)
    issues = critique(obs, plan) if plan else []
    record(
        "build",
        plan=plan,
        before=expected,
        changes=seq,
        issues=issues,
        file=digest(path),
    )
    live.plans += 1
    if issues or not seq:
        return idle(live, cfg, "没有通过复核的调整")
    done = 0
    for goal in seq:
        if live.cancel.is_set():
            return
        src, slot = goal["source"], goal["target"]
        pair = [src, slot]
        live.feedback[k] = f"Qwen · {src} → {slot}"
        p = capture("recheck")[k]
        before = safe(live, k, p, cfg, expected)
        if not before or before.get("panel") != "inventory":
            return idle(live, cfg, "现场或主栏有变化")
        info, items, _ = observed(before)
        if src not in items or info["主栏"].get(slot) != goal["prior"]:
            return idle(live, cfg, "来源不可见或目标变化")
        cmd = invoke(live, k, p, pair)
        if gesture(cmd, False):
            fresh = capture("check")[k]
            check = safe(live, k, fresh, cfg, expected)
            if (
                not check
                or src not in observed(check)[1]
                or not pointer(live, k, cmd, cv2.imread(fresh), move, cfg)
            ):
                return idle(live, cfg, "库存发生变化或没有指针回执")
            if live.cancel.wait(0.58):
                return
        elif not gesture(cmd, True):
            return idle(live, cfg, "未定位装备")
        hover = capture("hover")[k]
        hovered = safe(live, k, hover, cfg, expected)
        if not hovered or hovered.get("panel") != "inventory":
            return idle(live, cfg, "重新判断现场")
        proof = read_title(hover)
        if proof["name"] in ("未知", ""):
            proof = details(hover)
        check = capture("confirm")[k]
        state = safe(live, k, check, cfg, expected)
        if not state:
            return idle(live, cfg, "现场或主栏有变化")
        cursor = live.pointers[k]
        match = receipt(src, proof, cursor, before, hovered) and receipt(
            src, proof, cursor, hovered, state
        )
        record(
            "identity",
            pair=pair,
            proof=proof,
            verified=match,
            titleTierAgrees=agrees(src, proof),
            file=digest(hover),
        )
        if not match:
            return idle(live, cfg, "说明与可见库存不一致")
        drag = invoke(live, k, check, pair, matchedTooltip=True, observedCard=True)
        if not gesture(drag, True):
            return idle(live, cfg, "没有确认拖动手势")
        if not pointer(live, k, drag, cv2.imread(check), move, cfg):
            return idle(live, cfg, "未收到拖动回执")
        for attempt in range(3):
            if live.cancel.wait(0.55):
                return
            latest = capture("outcome")[k]
            if florr_status.classify(str(latest)) != "playing":
                return idle(live, cfg, "场景改变")
            after = read_ui(latest)
            status = verify(goal, before, after)
            if status in ("confirmed", "wrong_slot"):
                break
        record(
            "equipped",
            before=expected,
            after=after.get("main"),
            status=status,
            pair=pair,
            file=digest(latest),
        )
        if status != "confirmed":
            return idle(live, cfg, status)
        expected = after["main"]
        done += 1
    return idle(live, cfg, f"已核对 {done} 格")
