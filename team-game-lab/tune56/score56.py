"""Recompute the live evaluation from anonymous files. Standard library only."""

import csv, json, sys, statistics, math
from pathlib import Path
from collections import Counter


def read(path):
    if not path.exists():
        return []

    def num(value):
        if not value:
            return None
        try:
            return int(value)
        except ValueError:
            try:
                return float(value)
            except ValueError:
                return value

    with path.open(encoding="utf-8") as f:
        return [{k: num(v) for k, v in x.items()} for x in csv.DictReader(f)]


def summary(rows):
    count = len(rows)
    plans = [r for r in rows if r["planned"]]
    duration = sorted(r["planner_s"] for r in plans)
    gather = [r for r in rows if r["selected"]]
    long = [r for r in gather if r["chosen_m"] >= 10]
    receipts = Counter(r["receipt"] or "not_executed" for r in long)
    surveys = Counter(r["survey"] for r in rows if r["survey"])
    successful = [r for r in long if r["matched"] > 0]
    kit = {
        k: dict(Counter(r["item"] or "other" for r in rows if r["action"] == k))
        for k in (
            "equip",
            "craft",
            "inspect",
            "smeltInput",
            "smeltFuel",
            "takeInput",
            "takeFuel",
            "takeOutput",
            "gather",
            "place",
            "secure",
        )
    }
    crafts = [r for r in rows if r["action"] == "craft"]
    return dict(
        experience=sum(bool(r["experience"]) for r in rows),
        craft_attempts=len(crafts),
        craft_gain=sum(r["product_delta"] > 0 for r in crafts),
        craft_unconfirmed=sum(r["receipt"] == "craft_unconfirmed" for r in crafts),
        craft_false_positive=sum(r["ok"] and r["product_delta"] <= 0 for r in crafts),
        plank_peak=max([r["plank_stock"] for r in rows] + [0]),
        dirt_stack_peak=max([r["cheap_stacks"] for r in rows] + [0]),
        knowledge=dict(Counter(r["knowledge"] for r in rows if r["knowledge"])),
        gear_observed=sum(r["gear_slots"] is not None for r in rows),
        actions=dict(Counter(r["action"] for r in rows)),
        items=kit,
        urgent=sum(r["urgent"] for r in rows),
        full=sum(r["free"] == 0 for r in rows),
        ore_peak=max([r["raw_iron"] for r in rows] + [0]),
        iron_peak=max([r["irons"] for r in rows] + [0]),
        diamond_peak=max([r["diamond"] for r in rows] + [0]),
        planner56=sum(r["planner56"] for r in rows),
        fallback56=sum(r["fallback56"] for r in rows),
        shifted56=sum(r["shifted56"] for r in rows),
        max_gear=max((r["gear_slots"] or 0 for r in rows), default=0),
        max_armor=max((r["armor_slots"] or 0 for r in rows), default=0),
        max_metal=max((r["metal"] for r in rows), default=0),
        equipped=sorted(set(r["gear"] for r in rows if r["gear"])),
        steps=count,
        versions=dict(Counter(r["version"] for r in rows)),
        plans=len(plans),
        planner_median=round(statistics.median(duration), 2) if plans else None,
        planner_p95=duration[math.ceil(0.95 * len(duration)) - 1] if plans else None,
        cited=sum(r["cited"] for r in rows),
        no_input=sum(not r["input"] for r in rows),
        errors=sum(r["error"] for r in rows),
        actor_packets=sum(r["actor_packet"] for r in rows),
        requested_runs=sum(
            r["requested"] is not None and r["frame"] == 1 for r in rows
        ),
        requested_frames=sum(r["requested"] is not None for r in rows),
        empty_packets=sum(r["empty_packet"] for r in rows),
        low_motion=sum(
            r["walking"] and r["move"] is not None and r["move"] < 0.1 for r in rows
        ),
        far_found=sum(r["preflight"] == "found" for r in long),
        far_found_positive=sum(r["preflight"] == "found" for r in successful),
        wait=sum(r["action"] == "wait" for r in rows),
        survey=surveys,
        wood_attempts=len(gather),
        positive_wood_steps=sum(r["matched"] > 0 for r in gather),
        far_attempts=len(long),
        far_positive=len(successful),
        far_quantity=sum(r["matched"] for r in successful),
        far_distances=[r["chosen_m"] for r in successful],
        far_receipts=receipts,
        distant_first_but_close_pickup=sum(
            r["chosen_m"] < 10 and r["first_m"] >= 10 and r["matched"] > 0
            for r in gather
        ),
        total_increase=sum(r["gain"] for r in rows),
        total_decrease=sum(r["spent"] for r in rows),
        spent_in_craft=sum(r["spent"] for r in rows if r["action"] == "craft"),
        spent_in_place=sum(r["spent"] for r in rows if r["action"] == "place"),
        spent_in_storage=sum(r["spent"] for r in rows if r["action"] == "secure"),
        recipe_mismatch=sum(r["mismatch"] for r in rows),
        close_steps=sum(
            r["enemy_after"] is not None and r["enemy_after"] <= 3 for r in rows
        ),
        enemy_steps=sum(r["enemy_after"] is not None for r in rows),
        alt_far=len([r for r in long if r["alternative"]]),
        alt_far_positive=sum(r["alternative"] for r in successful),
        stock_interstep_change=sum(
            v["wood_before"] - u["wood_after"]
            for u, v in zip(rows, rows[1:])
            if v["wood_before"] is not None
        ),
        stock_unexplained=sum(
            r["wood_after"] - r["wood_before"] - r["gain"] + r["spent"]
            for r in rows
            if r["wood_before"] is not None
        ),
    )


def overlap(start, end, offline):
    return sum(max(0, min(end, b) - max(start, a)) for a, b in offline)


def score(base, live=False):
    marks = read(base / "boundaries.csv")
    rows = read(base / "steps.csv")
    server = read(base / "events.csv")
    assert all(r["step"] == i for i, r in enumerate(rows, 1))
    seen = {}
    for row in rows:
        assert bool(row["tick"] >= 13000) == (row["phase"] == "night")
        for offer in str(row["seen"] or "").split():
            key, dist = offer.split("@")
            seen.setdefault(int(key), (row["step"], float(dist)))
        if row["selected"]:
            assert seen[row["selected"]] == (row["first_step"], row["first_m"])
            assert row["matched"] <= row["gain"]
            assert (row["selected"], row["chosen_m"]) in [
                (int(k), float(d))
                for k, d in (entry.split("@") for entry in row["seen"].split())
            ]
        assert row["matched"] == 0 or row["selected"]
    for i, m in enumerate(marks):
        assert m["phase"] == ("day" if not i % 2 else "night")
        assert m["left_s"] <= m["seconds"] <= m["right_s"]
        assert (
            m["left_tick"] > m["right_tick"]
            if not i % 2
            else m["left_tick"] < 13000 <= m["right_tick"]
        )
    if not live:
        assert len(marks) >= 7 and len(marks) % 2 == 1
        assert rows[-1]["seconds"] < marks[-1]["seconds"]
    offline = []
    start = None
    for e in server:
        if e["event"] == "leave":
            assert start is None
            start = e["seconds"]
        if e["event"] == "join":
            offline.append((start if start is not None else 0, e["seconds"]))
            start = None
    if start is not None:
        offline.append((start, max(rows[-1]["seconds"], marks[-1]["seconds"])))
    deaths = [e for e in server if e["event"] == "death"]

    def close_contact(data, end):
        # Non-overlapping windows after a first close observation.
        occupied = -1
        counts = Counter()
        for i, r in enumerate(data):
            t = r["seconds"]
            if t < occupied or r["enemy_after"] is None or r["enemy_after"] > 3:
                continue
            occupied = t + 15
            future = [
                e
                for e in server
                if t <= e["seconds"] < min(occupied, end)
                and e["event"] in ("death", "leave")
            ]
            if future:
                counts[future[0]["event"]] += 1
            elif occupied > end:
                counts["boundary"] += 1
            else:
                obs = [v for v in data[i + 1 :] if t + 8 <= v["seconds"] < occupied]
                if not obs:
                    counts["sparse"] += 1
                elif all(
                    v["enemy_after"] is None or v["enemy_after"] >= 6 for v in obs
                ):
                    counts["clear"] += 1
                else:
                    counts["still_near"] += 1
        return dict(counts)

    def period(a, b):
        left, right = a["seconds"], b["seconds"]
        data = [r for r in rows if left <= r["seconds"] < right]
        seconds = round(right - left, 3)
        gaps = overlap(left, right, offline)
        online = round(seconds - gaps, 3)
        ds = [d for d in deaths if left <= d["seconds"] < right]
        times = [left] + [r["seconds"] for r in data] + [right]
        return dict(
            start=left,
            seconds=seconds,
            online=online,
            offline=round(gaps, 3),
            online_percent=round(100 * online / seconds, 2),
            max_step_gap=round(max(y - x for x, y in zip(times, times[1:])), 3),
            deaths=len(ds),
            death_causes=Counter(d["cause"] for d in ds),
            deaths_per_10_online_min=round(600 * len(ds) / online, 2)
            if online
            else None,
            repeat_deaths_30s=sum(
                j["seconds"] - i["seconds"] <= 30 for i, j in zip(ds, ds[1:])
            ),
            contacts=close_contact(data, right),
            stock_first=a["logs_before"],
            stock_last=b["logs_before"],
            stock_next=b["logs_after"],
            **summary(data),
        )

    cycles = []
    for i in range(0, len(marks) - 2, 2):
        a, b, c = marks[i : i + 3]
        assert a["seconds"] < b["seconds"] < c["seconds"]
        cycles.append(dict(day=period(a, b), night=period(b, c), whole=period(a, c)))
    by_version = {
        v: summary([r for r in rows if r["version"] == v])
        for v in dict.fromkeys(r["version"] for r in rows)
    }
    total = period(marks[0], marks[-1]) if cycles and not live else summary(rows)
    return dict(completed=len(cycles), cycles=cycles, total=total, versions=by_version)


if __name__ == "__main__":
    data = score(
        Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "results",
        "--live" in sys.argv,
    )
    print(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
    )
