"""Score actual browser receipts after inference. Keep per-frame outputs private."""

from collections import Counter, defaultdict
from pathlib import Path
import csv
import statistics
import math


def save(path, rows):
    with path.open("w") as f:
        csvout = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator="\n")
        csvout.writeheader()
        csvout.writerows(rows)


def receipt(r, labels):
    source, target = r["pair"]
    drag = source != target
    events = r["events"]

    def inside(event, name):
        return any(
            s == name
            and max(
                abs(px * r["scale"] + r["offset"][0] - event[1]),
                abs(py * r["scale"] + r["offset"][1] - event[2]),
            )
            < radius * r["scale"]
            for s, px, py, radius in labels
        )

    valid = bool(
        len(events) >= 2
        and events[0][0] == "pointerdown"
        and events[-1][0] == "pointerup"
        and all(e[0] == "pointermove" for e in events[1:-1])
        and all(e[4] for e in events)
        and events[0][3] == events[-1][3] == 0
        and not r["invalid"]
    )
    src = valid and inside(events[0], source)
    dst = valid and inside(events[-1], target)
    shape = valid and (len(events) > 2) == drag
    return dict(
        n=1,
        down=int(src),
        up=int(dst),
        gesture=int(shape),
        ok=int(src and dst and shape),
        invalid=int(r["invalid"]),
        no_press=int(not events),
    )


def fixtures(d, rows, strict=True):
    from records49 import read

    truth = {Path(r["path"]).name: r["labels"] for r in rows if r["split"] == "test"}
    trials = read(d / "events.jsonl")
    coll = defaultdict(Counter)
    pairs = defaultdict(list)
    for r in trials:
        score = receipt(r, truth[r["file"]])
        task = "drag" if r["pair"][0] != r["pair"][1] else "click"
        coll[(task, r["scale"], r["actor"])].update(score)
        pairs[r["i"], r["j"]].append((r["actor"], r["init"], r["file"], r["pair"]))
    if strict:
        assert len(pairs) == 80
        for group in pairs.values():
            assert (
                len(group) == 2
                and group[0][1:] == group[1][1:]
                and {g[0] for g in group} == {"A16", "R49"}
            )
    return [
        dict(task=t, scale=s, actor=a, **scores)
        for (t, s, a), scores in sorted(coll.items())
    ]


def played(d, other="R49"):
    from records49 import read

    events = read(d / "events.jsonl")
    steps = read(d / "steps.jsonl")
    plans = read(d / "plans.jsonl")
    assert len(plans) == len(events) == 48
    for i in range(24):
        q = [r for r in plans if r["i"] == i]
        seen = [r for r in steps if r["i"] == i and r["step"] == 0]
        assert (
            len(q) == len(seen) == 2
            and len({(a["digest"], a["answer"]) for a in q}) == 1
        )
        assert seen[0]["start"] == seen[1]["start"] and {x["actor"] for x in seen} == {
            "A16",
            other,
        }
    out = []
    for actor in ["A16", other]:
        for kind in ["chess", "dock"]:
            batch = [r for r in events if r["actor"] == actor and r["kind"] == kind]
            assert len({r["i"] for r in batch}) == len(batch) == 12
            ids = {r["i"] for r in batch}
            moves = [r for r in steps if r["actor"] == actor and r["i"] in ids]
            times = sorted(r["sec"] * 1000 for r in moves)
            passed = sum(
                r["after"]["status"] == "success"
                if kind == "chess"
                else int(r["after"]["score"]) > int(r["before"]["score"])
                for r in batch
            )
            drag = sum(
                r["events"] == ["pointerdown"] + ["pointermove"] * 6 + ["pointerup"]
                for r in batch
            )
            out.append(
                dict(
                    actor=actor,
                    task=kind,
                    n=len(batch),
                    passed=passed,
                    drag6=drag,
                    actions=len(moves),
                    empty=sum(
                        not (
                            any(a["cmd"]["keys"])
                            or a["cmd"]["dx"]
                            or a["cmd"]["dy"]
                            or a["cmd"].get("wheel")
                        )
                        for a in moves
                    ),
                    median_ms=round(statistics.median(times), 2),
                    p95_ms=round(times[math.ceil(0.95 * len(times)) - 1], 2),
                    qwen_ms=round(
                        statistics.median(r["seconds"] for r in plans if r["i"] in ids)
                        * 1000,
                        2,
                    ),
                )
            )
    return out
