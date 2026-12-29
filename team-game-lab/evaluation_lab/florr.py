"""只读导出 Florr 实机动作记录和可复核的成对画面索引。

trace 按角色记录一次现场观察，replay 表示已有前后画面的历史记录。
两种材料可能记录同一局，不可当作独立留出测试。pass 只验证指定的界面
转换或重连步骤，不说明击杀、收益或生存。禁止输出提示词、坐标、时间、
原始输入、截图、昵称或任何未筛选的日志字段。
"""

from hashlib import sha256
import json
from pathlib import Path
import re


_HOME = Path.home()
_BASE = _HOME / ".dsh/team-game"
_LIVE = Path(__file__).resolve().parent.parent
_STATES = {"playing", "lobby", "offline", "lost", "afk", "unknown", "loading"}
_ROLES = {
    "enter": "menu_enter",
    "recover": "recovery_attempt",
    "ack": "disconnect_ack",
    "inventory": "inventory",
    "craft": "craft",
    "close": "menu_close",
    "talents": "talents",
    "learn": "learn",
    "advance": "tutorial",
    "garden": "mode_switch",
    "wait": "wait",
    **{f"equip{i}": "equipment" for i in range(1, 11)},
}
_TRANSITIONS = {
    "ack": ({"lobby", "playing"}, "确定", "disconnect_dialog"),
    "enter": ({"playing"}, "开始", "menu_enter"),
    "recover": ({"lobby", "playing"}, "继续", "death_recovery"),
}
_PICKUP = re.compile("捡取|拾取|掉落|收集.{0,8}花瓣")
_HEX = re.compile("[0-9a-f]{64}")


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _state(value):
    return value if isinstance(value, str) and value in _STATES else "unknown"


def _sample(source, key, scenario, detail, *, passed=False, digest=None):
    kind = "replay" if digest else "trace"
    detail.update(holdout=False, training_overlap="possible" if digest else "unknown")
    uid = sha256(f"florr/{kind}/{key}".encode()).hexdigest()[:32]
    result = dict(
        domain="florr",
        id="florr-" + uid,
        source=source,
        scenario=scenario,
        kind=kind,
        detail=detail,
        outcome="pass" if passed else "observed",
    )
    if digest:
        result["digest"] = digest
    return result


def _receipt(entry):
    """原始预测和页面实际接受的输入分开。只保留按键类别和是否移动。"""
    r = _mapping(entry)
    sent = bool(r) and r.get("sent", True) is True and isinstance(r.get("keys"), list)
    keys = (
        [k for part in r["keys"] if isinstance(part, list) for k in part]
        if sent
        else []
    )
    return dict(
        acknowledged=sent,
        moved=sent and bool(r.get("dx") or r.get("dy")),
        left_click="LB" in keys,
        space="Space" in keys,
    )


def _scenario(task, intent, text, danger):
    if task != "play":
        return _ROLES.get(task, "other")
    if danger or intent == "escape":
        return "avoidance"
    if _PICKUP.search(str(text)):
        return "pickup_search"
    return {"fight": "combat", "travel": "navigation"}.get(intent, "field")


def _logs():
    # 归档快照可选。仅发布 Python 模块时仍可读取本机安装目录。
    if _LIVE.name == "live":
        yield (
            _LIVE / "florr-equipment/events.jsonl",
            "live/florr-equipment/events.jsonl",
        )
    for name in ("actor-turns.previous", "actor-turns.jsonl"):
        yield _BASE / "logs" / name, ".dsh/team-game/logs/" + name


def _events():
    seen = set()
    for path, label in _logs():
        try:
            with path.open("rb") as stream:
                for line_no, line in enumerate(stream, 1):
                    try:
                        row = _mapping(json.loads(line))
                    except ValueError:
                        continue
                    if row.get("game") != "florr" or not (
                        _mapping(row.get("inputs")) or _mapping(row.get("blocked"))
                    ):
                        continue
                    # 内容标识不依赖轮转日志的文件名或行号。
                    key = sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
                    if key not in seen:
                        seen.add(key)
                        yield label, line_no, key, row
        except OSError:
            continue


def _chain_sample(chain, reason, state=None, elapsed=None):
    detail = dict(
        line=chain["line"],
        slot=chain["slot"],
        from_state=chain["state"],
        criterion="ack_lb_lobby_enter_lb_playing",
        enter_ack=chain["entered"],
        chain_status=reason,
    )
    if state:
        detail["after_state"] = state
    if elapsed is not None:
        detail["elapsed_s"] = round(elapsed, 2)
    return _sample(
        chain["source"],
        chain["id"],
        "reconnect_to_play",
        detail,
        passed=reason == "playing",
    )


def _traces():
    # 不跨日志文件拼接会话。重连要求同角色连续的离线确认、大厅点击、场内观测。
    pending = {}
    for source, line, key, row in _events():
        blocked = _mapping(row.get("blocked"))
        if blocked:
            for slot in blocked:
                chain = pending.pop((source, slot), None)
                if chain:
                    yield _chain_sample(chain, "interrupted")
            states = [_state(s) for s in blocked.values()]
            scenario = "afk_guard" if "afk" in states else "disconnect_cooldown"
            yield _sample(source, key, scenario, dict(line=line, states=sorted(states)))
            continue
        for slot, entry in row["inputs"].items():
            if not re.fullmatch("[A-F]", slot):
                continue

            def get(field):
                return _mapping(row.get(field)).get(slot)

            task = get("roles")
            state = _state(get("states"))
            receipt = _receipt(entry)
            danger = bool(get("urgent"))
            scenario = _scenario(task, get("intents"), get("objectives"), danger)
            detail = dict(
                line=line,
                slot=slot,
                state=state,
                urgent=danger,
                idle=entry == "模型未输出输入",
                **receipt,
            )
            if task == "play":
                combat = _mapping(get("combat"))
                hp, count = combat.get("hp"), combat.get("targets")
                if type(hp) in (int, float) and 0 <= hp <= 1:
                    detail["hp_estimate"] = hp
                if type(count) is int and 0 <= count <= 100:
                    detail["nearby_markers"] = count
                detail["pickup_objective"] = bool(
                    _PICKUP.search(str(get("objectives")))
                )
            t = row.get("time")
            chain = pending.pop((source, slot), None)
            if type(t) in (float, int):
                if chain and 0 < t - chain["last"] <= 60 and t - chain["start"] <= 120:
                    if state == "lobby" and not chain["entered"]:
                        chain.update(
                            last=t, entered=task == "enter" and receipt["left_click"]
                        )
                        pending[source, slot] = chain
                    elif state == "playing" and chain["entered"]:
                        yield _chain_sample(chain, "playing", state, t - chain["start"])
                    else:
                        yield _chain_sample(
                            chain, "unverified", state, t - chain["start"]
                        )
                elif chain:
                    yield _chain_sample(chain, "observation_gap")
                if (
                    state in ("offline", "lost")
                    and task == "ack"
                    and receipt["left_click"]
                ):
                    pending[source, slot] = dict(
                        line=line,
                        start=t,
                        last=t,
                        source=source,
                        slot=slot,
                        id=key + slot + "-chain",
                        entered=False,
                        state=state,
                    )
            elif chain:
                yield _chain_sample(chain, "missing_time")
            if task == "wait" and state == "playing" and not danger:
                continue
            yield _sample(source, key + slot, scenario, detail)
    for chain in pending.values():
        yield _chain_sample(chain, "end_of_log")


def _frames():
    for queue in ("actor-reconnect", "actor-progress/florr", "actor-review"):
        root = _BASE / "training" / queue
        for path in sorted(root.glob("*/sample.json")):
            if not _HEX.fullmatch(path.parent.name):
                continue
            try:
                meta = _mapping(json.loads(path.read_bytes()))
                if meta.get("game") != "florr":
                    continue
                before, after = (
                    sha256((path.parent / name).read_bytes()).hexdigest()
                    for name in ("actor.png", "after.png")
                )
            except (OSError, ValueError, UnicodeError):
                continue
            if (before, after) != (meta.get("before"), meta.get("after")):
                continue
            role = _mapping(meta.get("objective"))
            task = role.get("task")
            scenario = _scenario(
                task, role.get("intent"), role.get("text"), role.get("urgent")
            )
            evidence = _mapping(meta.get("evidence"))
            feedback = _mapping(evidence.get("feedback"))
            state = _state(evidence.get("state"))
            receipt = _receipt(meta.get("receipt"))
            detail = dict(
                frame="actor.png",
                after_digest=after,
                after_state=state,
                eligible_for_imitation=meta.get("eligible_for_imitation") is True,
                idle=meta.get("reason") == "empty",
                **receipt,
            )
            passed = False
            if task in _TRANSITIONS:
                states, label, name = _TRANSITIONS[task]
                inside = (
                    feedback.get("label") == label
                    and feedback.get("insideAfter") is True
                )
                passed = (
                    inside
                    and before != after
                    and evidence.get("kind") == "transition"
                    and state in states
                    and feedback.get("clicked") is True
                    and receipt["left_click"]
                )
                if passed:
                    scenario = name
                    detail["criterion"] = "verified_lb_and_state_change"
                elif inside and evidence.get("kind") == "pointer_entry":
                    detail["pointer_entry"] = True
                    if task == "recover":
                        scenario = "death_prompt"
            yield _sample(
                path.relative_to(_HOME).as_posix(),
                path.parent.name,
                scenario,
                detail,
                passed=passed,
                digest=before,
            )


def collect():
    """生成可分享的历史测试索引。缺少原始记录时跳过，不生成占位样本。"""
    yield from _traces()
    yield from _frames()
