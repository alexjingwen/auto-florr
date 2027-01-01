"""Read-only, post-run evaluation. No code in the game imports this file."""

from pathlib import Path
import math, json, statistics, sys
from collections import Counter


def load(d, name):
    p = d / (name + ".jsonl")
    return (
        [json.loads(l) for l in p.read_text().splitlines() if l] if p.is_file() else []
    )


def read(d, name, default=None):
    p = d / (name + ".json")
    return json.loads(p.read_bytes()) if p.exists() else default


def pct(x):
    a = sorted(x)
    if not a:
        return [None, None]
    return [round(statistics.median(a), 3), round(a[math.ceil(0.95 * len(a)) - 1], 3)]


def wood(name):
    return str(name).endswith(("_log", "_stem"))


def equipment(name):
    return str(name).endswith(
        (
            "_pickaxe",
            "_axe",
            "_sword",
            "_hoe",
            "_shovel",
            "_helmet",
            "_chestplate",
            "_leggings",
            "_boots",
        )
    ) or name in ("shield", "bow", "crossbow")


def countwood(d):
    return sum(n for k, n in d.items() if wood(k))


def ran(r):
    return r["status"] == "executed"


def harvest(r):
    return ran(r) and r["kind"] == "gather" and wood(r["name"])


def far(r):
    return harvest(r) and (r["distance"] or 0) >= 10


def received(r):
    return (
        harvest(r)
        and r["inputs"] > 0
        and r["ok"]
        and not r["dead"]
        and r["detail"] == "wood collected"
        and r["delta"].get(r["name"], 0) > 0
    )


def made(r):
    return (
        ran(r)
        and r["kind"] == "craft"
        and r["ok"]
        and not r["dead"]
        and r["delta"].get(r["name"], 0) > 0
    )


def placed(r):
    return (
        ran(r)
        and r["kind"] == "place"
        and r["ok"]
        and not r["dead"]
        and r["delta"].get(r["name"], 0) < 0
    )


def gain(r):
    if not ran(r) or r["dead"] or not r["ok"]:
        return False
    if r["kind"] == "gather":
        return (
            received(r) if wood(r["name"]) else any(v > 0 for v in r["delta"].values())
        )
    if r["kind"] == "wear":
        return (
            r["current"]["gear"] != r["after"]["gear"]
            and r["name"] in r["after"]["gear"].values()
        )
    if r["kind"] == "takeOutput":
        return any(v > 0 for v in r["delta"].values())
    return made(r) or (
        placed(r)
        and r["name"] in ("crafting_table", "furnace", "blast_furnace", "smoker")
    )


def flat(r):
    return (
        not r["dead"]
        and not r["delta"]
        and (r["move"] is not None and r["move"] < 1)
        and all(r["current"][k] == r["after"][k] for k in ("gear", "station", "held"))
        and not (r["ok"] and r["kind"] in ("clear", "place", "smeltInput", "smeltFuel"))
        and "block changed" not in r["detail"]
    )


def loops(rows):
    def key(r):
        return (
            (r["kind"], r["name"])
            if ran(r) and flat(r) and r["kind"] != "wait"
            else None
        )

    i = 0
    out = []
    while i < len(rows):
        a = rows[i]
        k = key(a)
        j = i + 1
        if k:
            while (
                j < len(rows)
                and key(rows[j]) == k
                and rows[j]["before"]["life"] == a["before"]["life"]
            ):
                j += 1
        if j - i >= 3:
            life = a["before"]["life"]
            future = rows[i + 3 : i + 8]
            win = next(
                (x for x in future if x["before"]["life"] == life and gain(x)), None
            )
            death = any(x["after"]["life"] != life for x in future)
            out.append(
                dict(
                    first=a["i"],
                    last=rows[j - 1]["i"],
                    n=j - i,
                    kind=k[0],
                    item=k[1],
                    outcome="gain"
                    if win
                    else "death"
                    if death
                    else "truncated"
                    if len(future) < 5
                    else "no_gain",
                    next_gain=win["i"] if win else None,
                )
            )
        i = j
    return out


def stalls(rows):
    # A contiguous run of five or more completed decisions without verified progress.
    result = []
    run = []
    for r in rows + [None]:
        if run and (
            not r
            or gain(r)
            or r["dead"]
            or r["before"]["life"] != run[-1]["before"]["life"]
        ):
            if len(run) >= 5:
                result.append(
                    dict(
                        first=run[0]["i"],
                        last=run[-1]["i"],
                        n=len(run),
                        seconds=round(run[-1]["end"] - run[0]["t"], 1),
                        wait=sum(x["kind"] == "wait" for x in run),
                        expired=sum(not ran(x) for x in run),
                    )
                )
            run = []
        if r and not gain(r) and not r["dead"]:
            run.append(r)
    return result


def milestone(rows):
    out = []
    seen = set()
    for r in rows:
        kind, item = r["kind"], r["name"]
        tags = []
        if received(r):
            tags.append("far_log" if far(r) else "near_log")
        if made(r):
            tags.append("craft:" + item)
        if placed(r):
            tags.append("place:" + item)
        if kind == "takeOutput" and gain(r):
            tags.append("takeOutput:" + item)
        for k, n in r["after"]["stock"].items():
            if n > 0 and (
                equipment(k)
                or k
                in (
                    "iron_ingot",
                    "raw_iron",
                    "furnace",
                    "crafting_table",
                    "cobblestone",
                    "coal",
                    "charcoal",
                    "cobbled_deepslate",
                    "diamond",
                )
            ):
                tags.append("inventory:" + k)
        if equipment(r["after"]["held"]):
            tags.append("held:" + r["after"]["held"])
        for item in r["after"]["gear"].values():
            if item:
                tags.append("wear:" + str(item))
        for tag in tags:
            if tag not in seen:
                out.append(
                    dict(
                        step=r["i"], span=r["until"], life=r["after"]["life"], event=tag
                    )
                )
                seen.add(tag)
    return out


def stats(rows):
    valid = [r for r in rows if r["valid"]]
    actions = [r for r in rows if ran(r)]
    farrows = [r for r in rows if far(r)]
    got = [r for r in rows if received(r)]
    answered = [r for r in rows if "error" not in r["meta"]]
    later = set()
    for r in got:
        if (
            not far(r)
            and r["uid"]
            and any(
                x["uid"] == r["uid"]
                and x["i"] < r["i"]
                and not received(x)
                and x["after"]["life"] == r["after"]["life"]
                for x in farrows
            )
        ):
            later.add(r["uid"])
    return dict(
        requests=len(rows),
        answered=len(answered),
        thinking=sum(x["meta"]["think"] for x in rows),
        valid=len(valid),
        executed=len(actions),
        statuses=dict(Counter(x["status"] for x in rows)),
        commands=dict(Counter(r["kind"] for r in actions)),
        completion_tokens=pct(
            r["meta"]["completion"]
            for r in answered
            if r["meta"].get("completion") is not None
        ),
        response_s=pct(r["meta"]["ms"] / 1000 for r in answered),
        submit_s=pct(r["at"] - r["t"] for r in actions),
        cycle_s=pct(r["end"] - r["t"] for r in rows),
        gate_s=round(sum(r.get("gate", 0) for r in rows), 2),
        opportunities=sum(
            any(wood(o["name"]) and o["distance"] >= 10 for o in r["gather"])
            for r in rows
        ),
        far_selected=sum(
            r["kind"] == "gather" and wood(r["name"]) and r["distance"] >= 10
            for r in rows
        ),
        far=len(farrows),
        far_sent=sum(bool(x["inputs"]) for x in farrows),
        far_targets=len({r["uid"] for r in farrows}),
        far_confirmed=sum(far(r) for r in got),
        far_units=sum(r["delta"][r["name"]] for r in got if far(r)),
        far_later=len(later),
        far_failed=dict(
            Counter(r["detail"].split(":")[0][:70] for r in farrows if not received(r))
        ),
        farthest=max((r["distance"] for r in got), default=None),
        wood_attempts=sum(harvest(x) for x in rows),
        wood_receipts=len(got),
        wood=sum(r["delta"][r["name"]] for r in got),
        crafted=dict(Counter(r["name"] for r in rows if made(r))),
        placed=dict(Counter(r["name"] for r in rows if placed(r))),
        iron_offers=sum(
            any(
                "iron" in (v or "")
                for k, v in x["menu"]
                if k in ("craft", "gather", "takeOutput")
            )
            for x in rows
        ),
        productive=sum(gain(r) for r in rows),
        held_max=sorted(
            {x["after"]["held"] for x in rows if equipment(x["after"]["held"])}
        ),
        worn_max=max((len(x["after"]["gear"]) for x in rows), default=0),
        empty_or_no_change=sum(flat(x) and x["kind"] != "wait" for x in actions),
        idle_visits=sum(
            r["kind"] in ("move", "play", "delegate") and not r["inputs"]
            for r in actions
        ),
        no_dispatch=sum(not x["inputs"] and x["kind"] != "wait" for x in actions),
        waited=sum(x["kind"] == "wait" for x in actions),
        gated=sum(bool(r.get("gate")) for r in rows),
        end_stock=rows[-1]["after"]["stock"] if rows else {},
        end_gear=rows[-1]["after"]["gear"] if rows else {},
    )


def deaths(d, rows, origin, limit):
    seq = []
    for x in load(d, "risk"):
        seq.append((x["t"], x["life"]))
    for r in rows:
        seq.extend(
            (
                (r["t"], r["before"]["life"]),
                (r["at"], r["current"]["life"]),
                (r["end"], r["after"]["life"]),
            )
        )
    b = read(d, "boundary")
    if b:
        seq.append((b["t"], b["state"]["life"]))
    c = load(d, "clock")
    seen = 0
    out = []
    for when, life in sorted(seq):
        if life <= seen:
            continue
        # Interpolate time-of-day between authoritative clock readings.
        l = next((i for i, y in enumerate(c) if y["t"] >= when), len(c) - 1)
        a = c[max(l - 1, 0)]
        b = c[l]
        tick = round(
            a["span"]
            + (b["span"] - a["span"])
            * min(1, max(0, (when - a["t"]) / (b["t"] - a["t"] or 1)))
        )
        if tick <= limit:
            out.extend(
                [dict(span=tick, night=(origin + tick) % 24000 >= 13000)]
                * (life - seen)
            )
        seen = life
    return out


def summary(d):
    m = read(d, "start")
    raw = load(d, "turn")
    rows = [r for r in raw if r["until"] <= m["goal"]]
    c = load(d, "clock")
    vis = load(d, "vision")
    mem = load(d, "resource")
    bound = read(d, "boundary")
    death = deaths(d, raw, m["tick"], m["goal"])
    cycles = []
    for i in range(math.ceil(min(m["goal"], c[-1]["span"]) / 24000)):
        g = [r for r in rows if i * 24000 < r["until"] <= (i + 1) * 24000]
        died = [x for x in death if i * 24000 < x["span"] <= (i + 1) * 24000]
        cycles.append(
            dict(
                day=i + 1,
                deaths=len(died),
                night_deaths=sum(x["night"] for x in died),
                **stats(g),
            )
        )
    results = stats(rows)
    results.update(
        arm=m["arm"],
        span=c[-1]["span"],
        seconds=c[-1]["t"],
        clock_samples=len(c),
        start_tick=c[0]["tick"],
        end_tick=c[-1]["tick"],
        censored=len(raw) - len(rows) + len(load(d, "censored")),
        deaths=len(death),
        night_deaths=sum(x["night"] for x in death),
        death_events=death,
        last_life=bound["state"]["life"] if bound else None,
        cycles=cycles,
        loops=loops(rows),
        stalls=stalls(rows),
        milestones=milestone(rows),
        frames=len(vis),
        urgent_frames=sum(x["urgent"] for x in vis),
        view_modes=dict(Counter(x["mode"] for x in vis)),
        idle_frames=sum(not x["sent"] for x in vis),
        frame_time=pct(x["end"] - x["t"] for x in vis),
        memory=dict(
            n=len(mem),
            peak=max((x["load"] or 0) for x in mem),
            pressure=max(x["pressure"] for x in mem),
            wired=max(x["wired"] for x in mem),
            disk_min=min(x["disk"] for x in mem),
            swap_start=mem[0]["swap"],
            swap_peak=max(x["swap"] for x in mem),
            swap_end=mem[-1]["swap"],
        ),
        resource_waits=sum(
            x.get("event") == "resource wait" for x in load(d, "alerts")
        ),
    )
    return results


if __name__ == "__main__":
    for n in sys.argv[1:]:
        s = summary(Path("runs") / n)
        print(
            n,
            {
                k: s[k]
                for k in "span requests thinking valid executed statuses response_s far far_confirmed wood deaths crafted held_max worn_max urgent_frames".split()
            },
        )
        print("loops", len(s["loops"]), "stalls", len(s["stalls"]), s["memory"])
