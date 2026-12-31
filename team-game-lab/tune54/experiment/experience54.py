"""Summarize only witnessed MC attempts for the offline Qwen editor."""

from collections import Counter
import json, re


def path_events(rows, slot):
    out = []
    for row in rows:
        role = (row.get("roles") or {}).get(slot) or {}
        result = (row.get("results") or {}).get(slot) or {}
        s = result.get("status")
        if not isinstance(s, dict) or s.get("kind") != "gather":
            continue
        distance = re.search(r"距离([0-9.]+)格需接近", role.get("text", ""))
        if not distance or not isinstance(result.get("delta"), dict):
            continue
        detail = str(s.get("detail", "")).lower()
        reason = (
            "成功"
            if s.get("ok")
            else "寻路超时"
            if "decide path" in detail
            else "目标变更"
            if "goal was changed" in detail
            else "超出操作距离"
            if "not in reach" in detail
            else "未确认"
        )
        out.append(
            dict(
                对象=s["name"],
                距离=float(distance.group(1)),
                回执=reason,
                同名增量=result["delta"].get(s["name"], 0),
            )
        )
    if not out:
        return {}
    return {
        "approach": dict(
            kind="aggregate",
            scope="local session",
            text="本机同一游戏版本的一组需接近采集记录，距离为格。"
            + json.dumps(out, ensure_ascii=False),
            focus="只报告本组远距离采集的对象、寻路回执和实际收益。不能断言远处目标一律不可达。goal 是核对回执和通路证据，不推荐新操作。",
        )
    }


def blocked_input(rows, slot):
    events = []
    for r in rows:
        if (r.get("authority") or {}).get(slot) != "lumine2":
            continue
        pkt = (r.get("packets") or {}).get(slot) or {}
        start = (r.get("start") or {}).get(slot)
        end = (r.get("end") or {}).get(slot)
        if not pkt or start is None or end is None:
            continue
        keys = {x for group in pkt.get("keys", []) for x in group}
        events.append(
            (
                bool(keys & set("wasd")),
                bool(pkt.get("dx") or pkt.get("dy")),
                start != end,
            )
        )
    if not events:
        return {}
    return {
        "urgent": dict(
            kind="aggregate",
            scope="local session",
            text="本机紧急接管回执，元组依次是是否产生移动键、是否转动视角、是否观察到位置变化，不推断因果。"
            + json.dumps([list(k) + [v] for k, v in Counter(events).items()])
            + "，每行末尾为次数。",
            focus="仅记录此批紧急接管中转动视角但未位移的回执。不要假设看到移动就已脱离危险，goal 只写复核信号。",
        )
    }


def motion_outcomes(rows, slot):
    """Count horizontal displacement, independent of input and reported intentions."""
    import math
    groups = {}
    for r in rows:
        role = (r.get("roles") or {}).get(slot) or {}
        if role.get("delegated"):
            mode="自主短时机动"
        elif (role.get("route") or {}).get("direction"):
            mode="明确方向通路"
        else:
            continue
        if ((r.get("results") or {}).get(slot) or {}).get("status")=="respawned":
            continue
        before,after=[(r.get(k) or {}).get(slot) for k in ("start","end")]
        if not all(p and all(type(p.get(k)) in (int,float) for k in "xz") for p in (before,after)):
            continue
        distance=math.hypot(*[after[k]-before[k] for k in "xz"])
        count=groups.setdefault(mode,{"次数":0,"水平位移不足0.05格":0})
        count["次数"]+=1
        count["水平位移不足0.05格"]+=int(distance<.05)
    if len(groups)<2:
        return {}
    return {"motion":dict(kind="aggregate",scope="local session",
        text="本机同一局的非配对记录，按每步执行前后水平位移统计。"+json.dumps(groups,ensure_ascii=False),
        focus="本批自主短时机动和明确方向通路各有多少次水平位移不足0.05格。样本不配对，不推断因果或胜负。")}
