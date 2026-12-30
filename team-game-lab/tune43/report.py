"""Audit synchronized trials before publishing aggregate results. No raw screenshots or prompts."""

from pathlib import Path
import collections, json, statistics
from history import write
from packet43 import R, sample_score

ROOT = Path.cwd()


def read(p):
    return list(map(json.loads, (ROOT / p).read_text().splitlines()))


def load(p):
    return json.loads((ROOT / p).read_text())


def stats(values):
    return {
        "models_joint_median_sec": round(
            statistics.median(r["elapsed"] for r in values), 4
        ),
        "mlx_peak_gib": round(max(r["peak"] for r in values), 3),
    }


def aggregate(events, seq):
    groups = collections.defaultdict(list)
    for r in events:
        groups[r["model"], "total"].append(r)
        groups[r["model"], r["game"]].append(r)
    for (model, g), rows in groups.items():
        a = [r for r in rows if not r["wait"]]
        w = [r for r in rows if r["wait"]]
        assert len(a) == len(w) * (2 if seq else 3)
        f = collections.Counter()
        for r in a:
            steps = r.get("steps", [r["result"]])
            if "score" in steps:
                f["score"] += 1
            elif "invalid" in steps:
                f["invalid"] += 1
            elif set(steps) == {"idle"}:
                f["idle"] += 1
            elif (
                r["after"]["cur"] >= 0
                and r["after"]["score"] == r["before"]["score"]
                and "progress" in steps
                and steps[-1] != "other"
            ):
                f["progress"] += 1
            else:
                f["other"] += 1
        b = collections.Counter(r["result"] for r in w)
        assert sum(f.values()) == len(a) and sum(
            b[k] for k in ("wait", "misfire", "invalid")
        ) == len(w)
        yield dict(
            model=model,
            game=g,
            active=len(a),
            **{k: f[k] for k in ["score", "progress", "idle", "other", "invalid"]},
            inactive=len(w),
            correct_wait=b["wait"],
            misfire=b["misfire"],
            wait_invalid=b["invalid"],
            steps=sum(len(r.get("steps", [0])) for r in rows),
        )


def audit(events, count, n):
    assert len(events) == count * n
    for i in range(count):
        batch = [r for r in events if r["i"] == i]
        assert len(set(r["model"] for r in batch)) == n
        assert len(set(r["digest"] for r in batch)) == 1
        assert all(
            r["before"] == batch[0]["before"] and r["wait"] == batch[0]["wait"]
            for r in batch
        )
        for r in batch:
            if r.get("diff"):
                assert r["diff"]["maximum"] <= 1 and r["diff"]["fraction"] < 0.001
            if r["result"] == "score":
                assert (
                    r["after"]["score"] < r["before"]["score"]
                    if r["game"] == "lights"
                    else r["after"]["score"] > r["before"]["score"]
                )
    print(
        "events",
        len(events),
        "unique starting images",
        len({r["digest"] for r in events}),
        "minor rendering variations",
        sum(bool(r.get("diff")) for r in events),
    )


def dev():
    cases = [
        r
        for r in json.loads((R / "manifest.json").read_text())
        if r["split"] == "valid"
    ]
    d = read("decoded.jsonl")
    assert [r["id"] for r in cases] == [r["id"] for r in d]
    pred = {k: [r["pred"][k] for r in d] for k in d[0]["pred"]}
    prior = ROOT.parent / "tune41/decoded.jsonl"
    if prior.is_file():
        last = read(prior)
        assert all(r["id"] == i for i, r in enumerate(last)) and len(last) == len(cases)
        for tag in ("conservative41", "active41"):
            pred[tag] = [r["results"][tag] for r in last]
    for name in ["spatial43", "careful43"]:
        pred[name] = load(name + ".json")["pred"]
    for name, answers in pred.items():
        for group in ["total", *sorted(set(r["group"] for r in cases))]:
            sel = [
                i
                for i, r in enumerate(cases)
                if group == "total" or r["group"] == group
            ]
            c = sample_score([cases[i] for i in sel], [answers[i] for i in sel])
            assert sum(
                c[k] for k in ["ok", "idle", "other", "invalid", "wait", "misfire"]
            ) == len(sel)
            yield dict(
                model=name,
                group=group,
                active=sum(cases[i]["active"] for i in sel),
                **{
                    k: c[k]
                    for k in ["ok", "idle", "other", "invalid", "wait", "misfire"]
                },
                reward=round(c["reward"], 5),
            )


if __name__ == "__main__":
    write("dev43.csv", dev())
    one = []
    memory = []
    for group in [".", "direct", "visual"]:
        batch = read(group + "/events.jsonl")
        one += batch
        memory.append(
            dict(
                batch=group if group != "." else "autoregressive",
                **stats(read(group + "/trace.jsonl")),
            )
        )
    audit(one, 56, 9)
    write("games43.csv", aggregate(one, False))
    seq = read("sequence/events.jsonl")
    fixed = ROOT / "dock/events.jsonl"
    if fixed.is_file():
        rerun = read(fixed)
        old = {(r["i"], r["model"]): r for r in seq if r["game"] == "dock"}
        assert set(old) == {(r["i"], r["model"]) for r in rerun}
        for r in rerun:
            ref = old[r["i"], r["model"]]
            assert r["before"] == ref["before"] and r["steps"][0] == ref["steps"][0]
        seq = [r for r in seq if r["game"] != "dock"] + rerun
    audit(seq, 48, 3)
    write("sequence43.csv", aggregate(seq, True))
    memory.append(dict(batch="sequence", **stats(read("sequence/trace.jsonl"))))
    confirm = read("confirm/events.jsonl")
    audit(confirm, 48, 2)
    write("confirm43.csv", aggregate(confirm, True))
    memory.append(dict(batch="confirm", **stats(read("confirm/trace.jsonl"))))
    write("resources43.csv", memory)
    write(
        "epochs43.csv",
        (
            dict(
                tag=n,
                epoch=r["epoch"],
                loss=r["loss"],
                metric=r["score"],
                peak_gib=r["peak"],
            )
            for n in ("ce43", "joint43", "wait43", "act43")
            for r in read(n + ".jsonl")
        ),
    )
    write(
        "packets43.csv",
        (
            dict(tag=n, **r)
            for n in ("spatial43", "careful43")
            for r in read(n + ".jsonl")
        ),
    )
