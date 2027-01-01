"""Validate private logs and export a minimal audit trail, excluding positions, dialogue, text or screenshots."""

import csv, json, math, sys, re, hashlib
from pathlib import Path
from collections import Counter
import score58 as s
import stages59


def audit(d, dest):
    cfg = s.read(d, "start")
    final = s.read(d, "done")
    clock = s.load(d, "clock")
    rows = s.load(d, "turn")
    risks = s.load(d, "risk")
    q = s.load(d, "poll")
    cut = s.load(d, "censored")
    r = s.summary(d)
    assert cfg["app"] == final["app"]
    assert final["goal"] == cfg["goal"] == 72000
    assert final["span"] == clock[-1]["span"] >= 72000
    assert cfg["tick"] == clock[0]["tick"] and clock[0]["span"] == 0
    assert all((cfg["tick"] + x["span"]) % 24000 == x["tick"] for x in clock)
    assert all(
        0 <= b["span"] - a["span"] <= 3200 and b["t"] >= a["t"]
        for a, b in zip(clock, clock[1:])
    )
    assert all(
        x["meta"].get("model", cfg["model"]) == cfg["model"]
        and x["kb"] == cfg["kb"] == 46
        for x in rows
    )
    assert all(
        not s.ran(x)
        or (x["valid"] and x["meta"]["think"] and x["meta"]["finish"] == "stop")
        for x in rows
    )
    assert (
        [x["i"] for x in q]
        == [x["i"] for x in rows + cut]
        == list(range(1, len(q) + 1))
    )
    assert all(a["prompt_hash"] == b["prompt_hash"] for a, b in zip(rows, q))
    assert q[0]["prompt_hash"] == cfg["prompt_hash"]
    assert all(x["dispatch"] >= x["span"] and x["until"] >= x["dispatch"] for x in rows)
    assert all(x["before"]["life"] == x["current"]["life"] for x in rows if s.ran(x))
    assert all(x["after"]["life"] >= x["before"]["life"] for x in rows)
    assert all(
        x["after"]["stock"].get(k, 0) - x["current"]["stock"].get(k, 0)
        == x["delta"].get(k, 0)
        for x in rows
        for k in set(x["current"]["stock"]) | set(x["after"]["stock"]) | set(x["delta"])
    )
    assert all(
        r[k] == sum(x[k] for x in r["cycles"])
        for k in (
            "far",
            "far_confirmed",
            "far_units",
            "wood",
            "wood_attempts",
            "requests",
            "thinking",
            "valid",
            "executed",
            "deaths",
            "night_deaths",
            "opportunities",
        )
    )
    r["sampled_tps"] = round(clock[-1]["span"] / clock[-1]["t"], 3)
    r["wraps"] = sum(b["tick"] < a["tick"] for a, b in zip(clock, clock[1:]))
    assert r["wraps"] == 3 and abs(r["sampled_tps"] - 20) < 0.5
    r["max_gap_s"] = round(max(b["t"] - a["t"] for a, b in zip(clock, clock[1:])), 3)
    r["life_at_end"] = final["life"]
    r["final_unfinished"] = [
        dict(i=x["i"], think=x["meta"]["think"], ms=x["meta"]["ms"]) for x in cut
    ]
    r["identity"] = cfg
    rows = [x for x in rows if x["until"] <= cfg["goal"]]
    r["stages"] = stages59.stats(rows)
    r["recovery"] = stages59.dropped_tool_recovery(rows, r["death_events"], cfg["goal"])
    r["craft_evidence"] = stages59.craft_evidence(rows)
    r["stages_per_cycle"] = [
        stages59.stats([x for x in rows if j * 24000 < x["until"] <= (j + 1) * 24000])
        for j in range(3)
    ]
    r["initial_stock"] = rows[0]["before"]["stock"]
    r["initial_gear"] = rows[0]["before"]["gear"]
    r["initial_health"] = rows[0]["before"]["hp"]
    r["initial_food"] = rows[0]["before"]["food"]
    r["initial_free"] = rows[0]["before"]["free"]
    r["preexisting_pick"] = r["initial_stock"].get("stone_pickaxe", 0)
    r["host_events"] = dict(
        Counter(x["event"] for x in s.load(Path("."), "host-" + d.name))
    )
    r["verified_response_s"] = s.pct(
        x["meta"]["ms"] / 1000 for x in rows if x["meta"]["think"] and x["valid"]
    )
    r["missing_think"] = dict(
        Counter(
            x["meta"].get("error") or x["meta"]["finish"]
            for x in rows
            if not x["meta"]["think"]
        )
    )
    r["vision_choices"] = sum(
        x["kind"] in ("move", "play", "delegate") and s.ran(x) for x in rows
    )
    # Also use the real game clock so slow planners do not benefit from taking fewer turns.
    ticks = [0] + [x["until"] for x in rows if s.gain(x)] + [cfg["goal"]]
    r["longest_no_gain_s"] = round(max(t - u for u, t in zip(ticks, ticks[1:])) / 20, 2)
    r["final_no_gain_s"] = round((ticks[-1] - ticks[-2]) / 20, 2)
    r["last_wood_s"] = round(
        max([x["until"] for x in rows if s.received(x)] or [0]) / 20, 2
    )
    r["longest_no_wood_s"] = round(
        max(
            b - a
            for a, b in zip(
                [0] + [x["until"] for x in rows if s.received(x)],
                [x["until"] for x in rows if s.received(x)] + [cfg["goal"]],
            )
        )
        / 20,
        2,
    )
    r["far_steps"] = [
        dict(i=x["i"], distance=x["distance"], item=x["name"], gain=s.received(x))
        for x in rows
        if s.far(x)
    ]
    r["loop_outcomes"] = dict(Counter(x["outcome"] for x in r["loops"]))
    r["max_stall_s"] = max([g["seconds"] for g in r["stalls"]] or [0])
    r["resource_alerts"] = dict(
        Counter(a.get("event") or a.get("error") for a in s.load(d, "alerts"))
    )
    r["work_by_day"] = []
    for i in range(3):
        part = [x for x in rows if 24000 * i < x["until"] <= 24000 * (i + 1)]
        r["work_by_day"].append(
            dict(
                day=i + 1,
                equip_pick_available=sum(
                    any(
                        k == "equip" and (v or "").endswith("_pickaxe")
                        for k, v in x["menu"]
                    )
                    for x in part
                ),
                equip_pick_selected=sum(
                    x["kind"] == "equip" and x["name"].endswith("_pickaxe")
                    for x in part
                ),
                stone_material_offers=sum(
                    any(
                        k == "gather"
                        and v
                        in (
                            "stone",
                            "cobblestone",
                            "deepslate",
                            "cobbled_deepslate",
                            "blackstone",
                        )
                        for k, v in x["menu"]
                    )
                    for x in part
                ),
                held_tools=sorted(
                    {
                        x["after"]["held"]
                        for x in part
                        if s.equipment(x["after"]["held"])
                    }
                ),
                final_inventory=part[-1]["after"]["stock"] if part else {},
                gear=part[-1]["after"]["gear"] if part else {},
                verified_s=s.pct(
                    x["meta"]["ms"] / 1000
                    for x in part
                    if x["meta"]["think"] and x["valid"]
                ),
                active_far_chances=sum(
                    s.ran(x)
                    and any(
                        s.wood(o["name"]) and o["distance"] >= 10 for o in x["gather"]
                    )
                    for x in part
                ),
            )
        )
    # A stable ordinal links anonymous action records to the timing and result tables.
    with (dest / ("steps-" + d.name + ".csv")).open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(
            "step observed_tick dispatch_tick feedback_tick day life_start life_end hp_end elapsed_ms response_ms think valid status kind item distance far_available inputs ok flat gain wood_confirmed wood_added held_tool worn_slots".split()
            + list(stages59.one(rows[0]))
        )
        for x in rows:
            b = x["after"]
            k = x["name"]
            assert not k or re.fullmatch("[a-z0-9_]+", k)
            w.writerow(
                [
                    x["i"],
                    x["span"],
                    x["dispatch"],
                    x["until"],
                    (x["until"] - 1) // 24000 + 1,
                    x["before"]["life"],
                    b["life"],
                    b["hp"],
                    round(1000 * (x["end"] - x["t"])),
                    x["meta"]["ms"],
                    int(x["meta"]["think"]),
                    int(x["valid"]),
                    x["status"],
                    x["kind"],
                    k,
                    x["distance"],
                    int(
                        any(
                            s.wood(o["name"]) and o["distance"] >= 10
                            for o in x["gather"]
                        )
                    ),
                    x["inputs"],
                    int(x["ok"]),
                    int(s.flat(x)),
                    int(s.gain(x)),
                    int(s.received(x)),
                    x["delta"][k] if s.received(x) else 0,
                    b["held"] if s.equipment(b["held"]) else "",
                    len(b["gear"]),
                ]
                + list(stages59.one(x).values())
            )
    (dest / ("summary-" + d.name + ".json")).write_text(
        json.dumps(r, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    )
    print(
        cfg["arm"],
        r["requests"],
        "ok",
        r["wraps"],
        r["sampled_tps"],
        "ticks/s",
        r["loop_outcomes"],
        r["max_stall_s"],
        r["verified_response_s"],
        r["far_failed"],
    )
    return r


if __name__ == "__main__":
    dest = Path("results")
    dest.mkdir(exist_ok=True)
    runs = [
        audit(Path("runs") / n, dest)
        for n in sys.argv[1:] or [w + a for w in "abc" for a in ("35", "flash")]
    ]
    for name in "abc":
        pair = [r["identity"] for r in runs if r["identity"]["scenario"] == name]
        if len(pair) == 2:
            assert {k for k in pair[0] if pair[0][k] != pair[1][k]} == {"model", "arm"}
