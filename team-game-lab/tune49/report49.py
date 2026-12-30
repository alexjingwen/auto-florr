"""Publish only aggregate counts. No private action streams or filenames."""

from collections import Counter, defaultdict
import hashlib
import json
import statistics
from pathlib import Path
from records49 import read, T
from score49 import save, played, fixtures, receipt

out = T / "results"


def checkpoints():
    rows = []
    for arm in ["v1", "v2", "v3", "v4", "v5"]:
        for epoch in [4, 8, 16, 24, 32]:
            d = json.loads((T / arm / f"eval-{epoch}.json").read_text())["result"]
            row = dict(arm=arm, epoch=epoch)
            for game in ["chess", "dock", "harbor", "inventory", "hud"]:
                for name in ["both", "pairs", "right", "labels"]:
                    row[game + "_" + name] = d.get(game, {}).get(name, "")
            rows.append(row)
    save(out / "checkpoints.csv", rows)


def planner():
    rows = []
    for case in ["first", "second", "third", "plans"]:
        data = read(T / (case + ".jsonl"))
        assert len(data) == 16
        inv = [r for r in data if r["kind"] == "inventory"]
        rows.append(
            dict(
                version=case,
                proposed=sum(r["plan"]["intent"] == "拖动" for r in inv),
                usable=sum(r["same"] for r in inv),
                view_talent=sum(
                    r["kind"] == "hud" and r["pair"] == ["天赋", "天赋"] for r in data
                ),
                retain=sum(
                    r["kind"] == "inspected" and r["plan"]["intent"] == "保留"
                    for r in data
                ),
                defer=sum(
                    r["kind"] == "risk"
                    and r["plan"]["intent"] == "暂缓"
                    and not r["pair"]
                    for r in data
                ),
                inspect_only=sum(
                    r["kind"] == "talents"
                    and r["plan"]["intent"] == "查看说明"
                    and not r["pair"]
                    for r in data
                ),
                median_s=round(statistics.median(r["seconds"] for r in data), 3),
            )
        )
    save(out / "planner.csv", rows)
    rows = []
    for r in read(T / "blind.jsonl"):
        a = r["pred"]
        rows.append(
            dict(
                lit=int(r["lit"]),
                reference=r["ref"],
                balance=a["balance"],
                unknown_price=int(a["priceQuote"] == "未知"),
                unknown_prereq=int(a["prerequisiteQuote"] == "未知"),
                unknown_state=int(a["state"] == "未知"),
                learned=int(a["state"] == "已学习"),
                effect=int(
                    a["node"] == "花瓣旋转"
                    and "2.5" in a["effectQuote"]
                    and "3.1" in a["effectQuote"]
                ),
                seconds=round(r["seconds"], 3),
            )
        )
    save(out / "talents.csv", rows)


def check():
    rows = read(T / "manifest.jsonl")
    assert len({r["sha"] for r in rows}) == len(rows)
    counts = Counter((r["game"], r["split"]) for r in rows)
    save(
        out / "data.csv",
        [dict(game=k[0], split=k[1], frames=v) for k, v in sorted(counts.items())],
    )
    truth = {Path(r["path"]).name: r["labels"] for r in rows if r["split"] == "test"}
    save(out / "fixture.csv", fixtures(T / "fixture", rows))
    groups = defaultdict(Counter)
    paired = defaultdict(list)
    for name in ["stress", "recheck", "novel"]:
        records = read(T / name / "events.jsonl")
        assert len(records) == 64
        for r in records:
            kind = "click" if r["pair"][0] == r["pair"][1] else "drag"
            batch = "new" if name == "novel" else "development"
            key = (batch, kind, r["actor"], r["scale"])
            groups[key].update(receipt(r, truth[r["file"]]))
            paired[batch, r["i"]].append(
                (
                    r["actor"],
                    r["init"],
                    r["file"],
                    r["pair"],
                    r["scale"],
                    r["offset"],
                    hashlib.sha256((T / name / f"{r['i']}.png").read_bytes()).digest(),
                )
            )
    assert len(paired) == 96
    for v in paired.values():
        assert (
            len(v) == 2
            and v[0][1:] == v[1][1:]
            and {q[0] for q in v} == {"R49", "R49b"}
        )
    save(
        out / "scales.csv",
        [
            dict(batch=b, task=k, actor=a, scale=s, **c)
            for (b, k, a, s), c in sorted(groups.items())
        ],
    )


def joint_timing():
    rows = read(T / "joint.jsonl")
    report = []
    for kind in sorted({r["kind"] for r in rows}):
        times = [r["seconds"] for r in rows if r["kind"] == kind]
        report.append(
            dict(kind=kind, n=len(times), median_s=round(statistics.median(times), 3))
        )
    save(out / "joint_timing.csv", report)


def games():
    summary = []
    for run, actor in [("final", "R49"), ("control", "R49b")]:
        summary.extend(dict(batch=run, **r) for r in played(T / run, actor))
    save(out / "browser.csv", summary)
    stats = []
    for run in ["final", "control", "fixture", "stress", "recheck", "novel"]:
        for actor in sorted({r["actor"] for r in read(T / run / "steps.jsonl")}):
            steps = [r for r in read(T / run / "steps.jsonl") if r["actor"] == actor]
            stats.append(
                dict(
                    batch=run,
                    actor=actor,
                    steps=len(steps),
                    p50_ms=round(1000 * statistics.median(r["sec"] for r in steps), 2),
                    shared_mlx_peak_gib=round(max(r["peak"] for r in steps), 3),
                )
            )
    save(out / "runtime.csv", stats)


if __name__ == "__main__":
    joint_timing()
    checkpoints()
    planner()
    check()
    games()
