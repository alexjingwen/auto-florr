"""Private source logs -> a minimal anonymized time series of observations and receipts.
Run locally beside track.py records. Never publish coordinates, raw screenshots or chat.
"""

import csv, json, math, sys
from pathlib import Path
from collections import Counter
import track


def at(r, key):
    return (r.get(key) or {}).get("A")


def wood(name):
    return (name or "").endswith(("_log", "_stem"))


def count(inv):
    return sum(v for k, v in inv if wood(k))


def tick(r):
    return at(r, "safety")["tick"]


def boundary(left, right, threshold):
    a, b = tick(left), tick(right)
    if a > b:
        a -= 24000
    assert a < threshold <= b
    return left["time"] + (right["time"] - left["time"]) * (threshold - a) / (b - a)


def target(o):
    return (o.get("name"), tuple((o.get("at") or {}).get(k) for k in ("x", "y", "z")))


def horizon(role):
    import re

    v = role.get("verify")
    if role.get("delegated") and isinstance(v, str):
        if "views" in role:
            n = role.get("views")
            return n if type(n) is int and n > 0 and v.strip() else None
        m = re.fullmatch(r"\s*([1-9][0-9]{0,2})\s*帧[，、, ]+(.+?)\s*", v)
        return int(m[1]) if m and m[2].strip() else None


def classify(result):
    status = result.get("status") or {}
    if isinstance(status, str):
        return "respawn" if status == "respawned" else "other"
    if not status:
        return ""
    detail = status.get("detail") or ""
    for msg, tag in (
        ("craft output unconfirmed", "craft_unconfirmed"),
        ("wood collected", "wood_collected"),
        ("wood pickup unconfirmed", "unconfirmed"),
        ("target not in reach", "out_of_reach"),
        ("target changed", "target_changed"),
        ("Took to long", "search_timeout"),
        ("pickup time budget expired", "pickup_timeout"),
        ("Digging aborted", "dig_aborted"),
        ("time budget expired", "action_timeout"),
        ("No path", "no_path"),
        ("not in view", "not_visible"),
        ("Server refused", "server_refused"),
    ):
        if msg in detail:
            return tag
    return "ok" if status.get("ok") else "failed"


def save(path, rows):
    if not rows:
        if path.name == "events.csv":
            path.write_text("seconds,event,cause\n")
        return
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def export(out, cycles=3):
    out.mkdir(exist_ok=True, parents=True)
    rr = track.read()
    starts = track.boundaries(rr)
    if not starts:
        raise ValueError("no dawn")
    completed = min(cycles, len(starts) - 1)
    dawns = [boundary(rr[i - 1], rr[i], 0) for i in starts[: cycles + 1]]
    origin = dawns[0]
    rel = lambda t: round(t - origin, 3)
    end = dawns[-1] if completed == cycles else rr[-1]["time"]
    # Preserve the exact observed boundary samples outside the scored intervals.
    spans = []
    for i in range(starts[0], len(rr)):
        if rr[i - 1]["time"] > end:
            break
        a, b = rr[i - 1 : i + 1]
        k = tick(b)
        if tick(a) > k + 12000 or tick(a) < 13000 <= k:
            mark = 0 if tick(a) > k else 13000
            t = boundary(a, b, mark)
            if t > end:
                continue
            spans.append(
                dict(
                    seconds=rel(t),
                    phase="day" if mark == 0 else "night",
                    left_s=rel(a["time"]),
                    left_tick=tick(a),
                    right_s=rel(b["time"]),
                    right_tick=k,
                    logs_before=count(at(a, "inventory")),
                    logs_after=count(at(b, "inventory")),
                )
            )
    save(out / "boundaries.csv", spans)
    ev = []
    for t, kind, message in track.server():
        if not origin <= t < end:
            continue
        if kind == "death":
            if (
                "has made the advancement" in message
                or "has completed the challenge" in message
            ):
                continue
            if "was slain by" in message or "was shot by" in message:
                cause = (
                    message.split(" by ", 1)[1]
                    .split(" using ", 1)[0]
                    .split(" wearing ", 1)[0]
                )
                cause = (
                    cause
                    if cause
                    in (
                        "Zombie",
                        "Drowned",
                        "Spider",
                        "Skeleton",
                        "Husk",
                        "Cave Spider",
                        "Stray",
                        "Creeper",
                        "Baby Zombie",
                        "Enderman",
                    )
                    else "other_mob"
                )
            else:
                cause = {
                    "drowned": "drowning",
                    "fell from a high place": "fall",
                    "hit the ground too hard": "fall",
                    "was blown up by Creeper": "Creeper",
                    "suffocated in a wall": "suffocation",
                    "starved to death": "starvation",
                }.get(message, "other")
        else:
            cause = ""
        ev.append(dict(seconds=rel(t), event=kind, cause=cause))
    save(out / "events.csv", ev)
    rows = []
    ids = {}
    first = {}
    for i in range(starts[0], len(rr)):
        r = rr[i]
        if r["time"] >= end and completed == cycles:
            break
        role = at(r, "roles")
        route = role.get("route") or {}
        kind = route.get("kind") or (
            "urgent"
            if role.get("urgent")
            else "delegated"
            if role.get("delegated")
            else "move"
            if route.get("direction")
            else role.get("task", "")
        )
        risk = at(r, "observedRisk") or {}
        before = risk.get("safety") or {}
        after = at(r, "safety")
        new = at(r, "results") or {}
        delta = new.get("delta") or {}
        rcv = at(r, "inputs")
        status = classify(new)
        a, b = at(r, "start") or {}, at(r, "end") or {}
        horiz = None
        if status != "respawn" and all(
            isinstance(p.get(k), (float, int)) for k in ("x", "z") for p in (a, b)
        ):
            horiz = round(math.hypot(a["x"] - b["x"], a["z"] - b["z"]), 3)
        choice = at(r, "chosenResource") or {}
        offers = [
            o for o in at(r, "resourceOffers") or [] if wood(o["name"]) and o.get("at")
        ]
        for o in offers:
            key = target(o)
            if key not in ids:
                ids[key] = len(ids) + 1
                first[key] = (o["distance"], len(rows) + 1)
        iswood = wood(choice.get("name"))
        key = target(choice)
        selected_id = ids.get(key) if iswood else None
        name = choice.get("name")
        search = at(r, "resourceSurvey") or {}
        planned = int(r.get("plannerSeconds") is not None and not role.get("urgent"))
        plan_s = r["plannerSeconds"] if planned else None
        nodes = r.get("strategyNodes") or []
        gain = sum(max(n, 0) for k, n in delta.items() if wood(k))
        spent = sum(max(-n, 0) for k, n in delta.items() if wood(k))
        matched = max(delta.get(name, 0), 0) if iswood else 0
        has_pre = at(r, "preInventory") is not None
        sums = count(at(r, "inventory") or [])
        kind_map = [
            z.get("预检")
            for z in at(r, "pathChecks") or []
            if z.get("对象") == name and z.get("距离") == choice.get("distance")
        ]
        preflight = (
            "direct"
            if choice.get("visible")
            else {
                "搜到抵达路线": "found",
                "预算内未搜完": "incomplete",
                "局部搜索未找到路线": "noPath",
            }.get(kind_map[0] if len(kind_map) == 1 else None, "unknown")
        )
        pkt = at(r, "packets") or {}
        keys = {k for group in pkt.get("keys") or [] for k in group}
        aim = bool(pkt.get("dx") or pkt.get("dy") or pkt.get("wheel"))
        idle = int(bool(pkt) and not aim and not keys)
        verify = new.get("status") or {}
        ok = int(bool(isinstance(verify, dict) and verify.get("ok")))
        import re

        items = Counter()
        for item, qty in at(r, "inventory") or []:
            items[item] += qty
        material = route.get("name") or ""
        if not isinstance(material, str) or not re.fullmatch(
            "[a-z0-9_]{1,60}", material
        ):
            material = ""
        facts = r.get("kbVersion") or {}
        assert not facts or isinstance(facts, dict)

        gear = at(r, "gear")
        stats = role.get("policyStats") or {}
        rows.append(
            dict(
                step=len(rows) + 1,
                seconds=rel(r["time"]),
                tick=tick(r),
                version=r["strategyVersion"].removeprefix("prompt"),
                phase="night" if after["night"] else "day",
                action=kind,
                planner56=int(planned and role.get("policy") == "qwen56"),
                fallback56=int(planned and bool(role.get("policyFallback"))),
                shifted56=int(planned and stats.get("changed", False)),
                max_prob_delta=stats.get("maxShift") if planned else None,
                experience=stats.get("sampleCount") if planned else None,
                knowledge=facts.get("version"),
                item=material,
                urgent=int(bool(role.get("urgent"))),
                furnaces=items["furnace"],
                irons=items["iron_ingot"],
                raw_iron=items["raw_iron"],
                diamond=items["diamond"],
                product_delta=delta.get(material, 0) if kind == "craft" else None,
                plank_stock=sum(v for k, v in items.items() if k.endswith("_planks")),
                tools=sum(
                    v
                    for k, v in items.items()
                    if k.endswith(("_pickaxe", "_sword", "_axe"))
                ),
                cheap_stacks=sum(1 for k, v in at(r, "inventory") or [] if k == "dirt"),
                gear_slots=len(gear) if isinstance(gear, dict) else None,
                armor_slots=sum(k != "off-hand" for k in gear)
                if isinstance(gear, dict)
                else None,
                gear=" ".join(sorted(gear.values())) if isinstance(gear, dict) else "",
                held_tools=" ".join(
                    sorted(
                        k
                        for k in items
                        if k.endswith(
                            (
                                "_sword",
                                "_axe",
                                "_shovel",
                                "_pickaxe",
                                "_spear",
                                "_boots",
                                "_helmet",
                                "_chestplate",
                                "_leggings",
                            )
                        )
                        or k in ("shield", "bow", "crossbow")
                    )
                ),
                metal=sum(
                    n
                    for k, n in items.items()
                    if k.startswith(("raw_", "iron_ingot", "diamond"))
                ),
                planned=planned,
                planner_s=plan_s,
                cited=int(planned and bool(nodes) and role.get("node") in nodes),
                hp_before=round(risk["health"], 2),
                hp_after=round(at(r, "health"), 2),
                enemy_before=before.get("enemyDistance"),
                enemy_after=after.get("enemyDistance"),
                ray_blocked=int(bool(before.get("enemyRayBlocked")))
                if before.get("enemy")
                else None,
                input=int(rcv == 1),
                error=int(not isinstance(rcv, (int, bool))),
                move=horiz,
                actor_packet=int(bool(pkt)),
                empty_packet=idle,
                walking=int(bool(keys & set("wasd"))),
                frame=r.get("delegatedFrame"),
                requested=horizon(role),
                preflight=preflight if iswood else None,
                alternative=int(bool(iswood and "另一列" in (role.get("text") or ""))),
                mismatch=int(role.get("decisionStatus") == "recipe_mismatch"),
                free=at(r, "inventoryFree"),
                wood_before=count(at(r, "preInventory").items()) if has_pre else None,
                wood_after=sums,
                gain=gain,
                spent=spent,
                matched=matched,
                ok=ok,
                receipt=status,
                survey=search.get("search"),
                rank=search.get("rank"),
                offered=len(offers),
                selected=selected_id,
                chosen_m=choice.get("distance") if iswood else None,
                first_m=first[key][0] if selected_id else None,
                first_step=first[key][1] if selected_id else None,
                seen=" ".join(f"{ids[target(o)]}@{o['distance']}" for o in offers),
            )
        )
    save(out / "steps.csv", rows)
    return rows, spans, ev


if __name__ == "__main__":
    rows, spans, ev = export(Path(sys.argv[1] if len(sys.argv) > 1 else "metrics"))
    print(
        len(rows), len(spans), Counter(r["cause"] for r in ev if r["event"] == "death")
    )
    print(
        "wood",
        Counter(r["receipt"] for r in rows if r["selected"]),
        sum(r["gain"] for r in rows),
        sum(r["spent"] for r in rows),
        rows[-1]["wood_after"],
    )
