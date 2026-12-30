"""Generate public aggregate tables from local experiments. Exclude images and commands."""

import csv
import json
import os
import statistics
from collections import Counter
from pathlib import Path

T = Path(os.environ["T"])
P = T / "results"


def lines(file):
    return [json.loads(x) for x in file.read_text().splitlines()]


def table(name, values):
    with (P / (name + ".csv")).open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=values[0].keys(), lineterminator="\n")
        w.writeheader()
        w.writerows(values)


def load(name):
    with (P / (name + ".csv")).open() as f:
        return list(csv.DictReader(f))


def checkpoints():
    keys = json.loads((P / "probe.json").read_text())
    mc = json.loads((P / "mc47.json").read_text())
    old = load("mc_replay")
    controls = {r["model"]: r for r in load("directions")}
    held = {r["model"]: r for r in load("heldout")}
    florr = lines(P / "florr.jsonl")
    curve = []
    for line in (T / "fit.log").read_text().splitlines():
        if line.startswith("replay44-48-"):
            file, loss, peak, conflict = line.split()
            curve.append(
                {
                    "model": Path(file).stem,
                    "loss": loss,
                    "peak_gib": peak,
                    "projected": conflict if "-p" in file else "",
                }
            )
    assert len(curve) == 16
    table("learning", curve)
    summary = []
    for k, row in keys.items():

        def total(key, k=k):
            return sum(int(q[key]) for q in old if q["model"] == k)

        f = [r for r in florr if r["model"] == k]
        assert len(f) == 3 and total("packets") == 183
        assert sum(row[n + "_n"] for n in ("arrow", "tap", "hold", "wait")) == 608
        summary.append(
            {
                "model": k,
                "commands": sum(row[n] for n in ("arrow", "tap", "hold", "wait")),
                "arrow": row["arrow"],
                "tap": row["tap"],
                "hold": row["hold"],
                "wait": row["wait"],
                "qwen_direction": controls[k]["exact"],
                "florr_hit": sum(y["hit"] for y in f),
                "florr_idle": sum(y["wait"] for y in f),
                "mc_empty": total("empty"),
                "mc_unfocused": total("unfocused_lb"),
                "mc_retained": total("dirt_press_retained"),
                "dig_dev": mc[k]["dev"],
                "dig_transfer": mc[k]["transfer"],
                "mc96_empty": mc[k]["empty"],
                "florr_small": held[k]["florr"],
                "menu_same": held[k]["panel_same"],
                "cmd20": held[k]["commands"],
            }
        )
    table("checkpoints", summary)


def summarize(rows):
    a = [r for r in rows if not r["wait"]]
    w = [r for r in rows if r["wait"]]
    return {
        "actions": len(a),
        "scored": sum("score" in r["steps"] for r in a),
        "idle": sum(set(r["steps"]) == {"idle"} for r in a),
        "idle_steps": sum(r["steps"].count("idle") for r in a),
        "steps": sum(len(r["steps"]) for r in a),
        "invalid": sum("invalid" in r["steps"] for r in a),
        "wait": len(w),
        "misfires": sum(r["result"] != "wait" for r in w),
    }


def browser():
    rows = []
    cost = []
    for run, n in [("paired", 3), ("validation", 5)]:
        path = T / run
        events = lines(path / "events.jsonl")
        commands = lines(path / "joint_plans.jsonl")
        times = lines(path / "trace.jsonl")
        inputs = lines(path / "inputs.jsonl")
        assert (
            len(commands)
            == len(times)
            == len(inputs)
            == sum(len(r["steps"]) for r in events)
        )
        idx = 0
        poses = {}
        for r in events:
            i = r["i"]
            assert i == inputs[idx]["i"]
            key = (r["digest"], r["before"], inputs[idx]["start"])
            assert poses.setdefault(i, key) == key
            idx += len(r["steps"])
        assert len(events) == 48 * n and len(poses) == 48
        plans = [r for r in commands if not r["reused"]]
        cost.append(
            {
                "batch": run,
                "models": n,
                "observations": len(times),
                "calls": len(plans),
                "reused": len(commands) - len(plans),
                "planner_median_ms": round(
                    1000 * statistics.median(r["seconds"] for r in plans)
                ),
                "joint_median_ms": round(
                    1000 * statistics.median(r["elapsed"] for r in times)
                ),
                "peak_mlx_gib": round(max(r["peak"] for r in times), 3),
            }
        )
        for k in sorted({r["model"] for r in events}):
            subset = [r for r in events if r["model"] == k]
            assert len({r["i"] for r in subset}) == len(subset) == 48
            for g in ["all", *sorted({r["game"] for r in subset})]:
                a = [r for r in subset if g == "all" or r["game"] == g]
                rows.append(dict(batch=run, model=k, game=g, **summarize(a)))
    table("browser", rows)
    table("times", cost)


def prompt():
    rows = []
    for name, file in [
        ("florr-tier", "decisions.jsonl"),
        ("florr-tier", "blind.jsonl"),
        ("florr-upgrade", "blind.jsonl"),
        ("florr-upgrade", "structured.jsonl"),
    ]:
        cohort = [r for r in lines(T / file) if r.get("dataset", "florr-tier") == name]
        for arm in sorted({r["arm"] for r in cohort}):
            a = [r for r in cohort if r["arm"] == arm]
            counts = Counter(r["task"] for r in a)
            rows.append(
                {
                    "batch": name,
                    "arm": arm,
                    "n": len(a),
                    "eligible": sum(bool(r["pairs"]) for r in a),
                    "same": sum(r["same"] for r in a),
                    "wear": counts["wear"],
                    "close": counts["close"],
                    "wait": counts["wait"],
                    "error": counts["error"],
                    "no_pair_wear": sum(
                        not r["pairs"] and r["task"] == "wear" for r in a
                    ),
                    "median_seconds": round(statistics.median(r["sec"] for r in a), 2),
                }
            )
    assert len(rows) == 6
    table("prompt", rows)


if __name__ == "__main__":
    checkpoints()
    browser()
    prompt()
