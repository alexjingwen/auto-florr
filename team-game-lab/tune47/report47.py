"""Reconcile private command and action traces, release only aggregate counts."""

from pathlib import Path
import os, json, csv, statistics, hashlib
from collections import Counter, defaultdict

T = Path(os.environ["T"])
results = T / "results"
os.umask(0o077)


def lines(path):
    return [json.loads(v) for v in (T / path).read_text().splitlines()]


def write(name, data):
    with (results / (name + ".csv")).open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=data[0].keys(), lineterminator="\n")
        w.writeheader()
        w.writerows(data)


def browser(names):
    out = []
    for batch in names:
        events = lines(batch + "/events.jsonl")
        ptr = 0
        counts = defaultdict(Counter)
        if batch != "team":
            trace = lines(batch + "/trace.jsonl")
            inputs = lines(batch + "/inputs.jsonl")
            plans = lines(batch + "/joint_plans.jsonl")
            assert len(trace) == len(inputs) == len(plans)
        else:
            plans = lines(batch + "/plans.jsonl")
        with (T / batch / "receipts.jsonl").open("w") as f:
            for e in events:
                tag = e["model"]
                c = counts[tag, e["game"]]
                c["tasks"] += 1
                kind = (
                    e["result"]
                    if e["wait"]
                    else "score"
                    if "score" in e["steps"]
                    else "empty"
                    if set(e["steps"]) == {"idle"}
                    else "invalid"
                    if "invalid" in e["steps"]
                    else "other"
                )
                c[kind] += 1
                for j, status in enumerate(e["steps"]):
                    q = plans[ptr]
                    if batch == "team":
                        assert q["i"] == e["i"] and q["sha"] == e["digest"]
                        r = q
                    else:
                        a = inputs[ptr]
                        t = trace[ptr]
                        assert t["i"] == a["i"] == e["i"] and t["prompt"] == q["source"]
                        r = dict(
                            q,
                            frame=str(a["n"]) + ".png",
                            start=a["start"],
                            command=a["actions"][tag],
                            raw=t["raw"][tag],
                        )
                    assert (T / batch / r["frame"]).exists()
                    print(
                        json.dumps(
                            dict(
                                r,
                                model=tag,
                                scene=e["i"],
                                game=e["game"],
                                wait=e["wait"],
                                step=j,
                                status=status,
                                after=e["after"] if j == len(e["steps"]) - 1 else None,
                            ),
                            ensure_ascii=False,
                        ),
                        file=f,
                    )
                    ptr += 1
        assert ptr == len(plans)
        summary = defaultdict(Counter)
        for (tag, g), c in counts.items():
            summary[tag].update(c)
            out.append(
                dict(
                    batch=batch,
                    model=tag,
                    game=g,
                    **{
                        k: c[k]
                        for k in (
                            "tasks",
                            "score",
                            "empty",
                            "other",
                            "invalid",
                            "wait",
                            "misfire",
                        )
                    },
                )
            )
        print(batch, len(events), len(plans), dict(summary))
    write("browser", out)


def mc():
    data = []
    for i in range(1, 9):
        folder = f"mc{i}"
        rs = lines(folder + "/events.jsonl")
        first = rs[0]["before"]
        last = rs[-1]["after"]
        release = sum(bool(r["receipt"]["released"]) and r["idle"] for r in rs)

        def inventory(s):
            return sum(c for _, c in s["inventory"])

        repeated = sum(
            r["action"] == p["action"]
            and r["goal"] == p["goal"]
            and r["before"]["cursor"] == r["after"]["cursor"]
            and r["before"]["inventory"] == r["after"]["inventory"]
            for p, r in zip(rs, rs[1:])
        )
        data.append(
            dict(
                trial=i,
                reader=rs[0]["diagnostics"]["reader"],
                n=len(rs),
                raw_idle=sum(r["idle"] for r in rs),
                release=release,
                server_idle=sum(r["receipt"]["idle"] for r in rs),
                repeat_signal=repeated,
                min_health=min(r["after"]["health"] for r in rs),
                life_change=last["life"] - first["life"],
                items_before=inventory(first),
                items_after=inventory(last),
                actor_ms=round(1000 * statistics.median(r["actor_s"] for r in rs)),
                peak=round(max(r["diagnostics"]["peakGiB"] for r in rs), 3),
            )
        )
    write("mc", data)
    print(
        "MC",
        [
            (
                r["trial"],
                r["n"],
                r["raw_idle"],
                r["server_idle"],
                r["items_after"],
                r["min_health"],
            )
            for r in data
        ],
    )


def validate():
    a = lines("full_fit.jsonl")
    seen = set()
    for r in a:
        assert r["id"] not in seen
        seen.add(r["id"])
        assert hashlib.sha256(Path(r["frame"]).read_bytes()).hexdigest() == r["sha"]
        assert Path(r["features"]).is_file()
        assert r["goal"] and r["planner"] and r["target"]
        if r["supervision"] == "observed":
            assert r["target"] == r["action"]
    c = Counter((r["game"], r["source"], r["supervision"]) for r in a)
    write(
        "sources",
        [dict(game=k[0], source=k[1], label=k[2], n=n) for k, n in sorted(c.items())],
    )
    print("training", len(a), Counter(r["supervision"] for r in a))
    fr = lines("history/events.jsonl")
    write(
        "history",
        [
            dict(
                label=k,
                frames=len(s),
                plan=sum(r["command_match"] for r in s),
                both=sum(r["command_match"] and r["hit"] for r in s),
            )
            for k in sorted({r["expected"] for r in fr})
            for s in [[r for r in fr if r["expected"] == k]]
        ],
    )


if __name__ == "__main__":
    import sys

    mc()
    validate()
    browser(
        sys.argv[1:]
        or ["team", "pair", "feedback", "final", "clarify", "longer", "observe"]
    )
