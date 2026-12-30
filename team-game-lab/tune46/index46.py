"""Build private episode indices and publish only aggregate counters."""

from dataset46 import records, T
from plan46 import valid
import sys, hashlib, json, csv, os, statistics
from collections import defaultdict, Counter

os.umask(0o077)


def lines(path):
    return list(map(json.loads, path.read_text().splitlines()))


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def save(name, rows):
    with (T / "results" / (name + ".csv")).open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def label(r):
    if not valid(r["goal"]):
        return "planner_review"
    if r["empty"]:
        return "idle"
    if not r["sent"]:
        return "not_sent"
    if r["game"] == "runner":
        if "state0" not in r:
            return "passive"
        return (
            "lane_changed"
            if r["state0"]["lane"] != r["state1"]["lane"] and not r["done"]
            else "passive"
        )
    if r["score_delta"] > 0:
        return "gain"
    if r["score_delta"] < 0:
        return "loss"
    if (
        r["game"] == "lights"
        and "state0" in r
        and r["state0"]["cell"] != r["state1"]["cell"]
    ):
        return "cell_changed"
    if r["sha"] == r["sha_after"] and r["cursor"] == r["cursor_after"]:
        return "unchanged"
    return "review"


def index(names):
    (T / "results").mkdir(exist_ok=True)
    sources = {v["id"]: v["kind"] for v in lines(T / "sources.jsonl")}
    grouped = defaultdict(list)
    seen = set()
    rows = []
    refs = set()
    for name in names:
        last = {}
        for r in records(name):
            assert r["id"] not in refs
            refs.add(r["id"])
            for f, k in [("before", "sha"), ("after", "sha_after")]:
                assert sha(T / name / "frames" / r[f]) == r[k]
            e = r["episode"]
            prev = last.get(e)
            if prev:
                assert (
                    r["step"] == prev["step"] + 1
                    and prev["sha_after"] == r["sha"]
                    and prev["cursor_after"] == r["cursor"]
                    and prev["score1"] == r["score0"]
                )
            else:
                assert r["step"] == 0
            last[e] = r
            split = (
                "fit"
                if name == "run1" and e[:2] in ("00", "01")
                else "dev"
                if name in ("run1", "run2")
                else "future"
            )
            what = label(r)
            item = dict(
                id=r["id"],
                split=split,
                used=sources.get(r["id"]),
                label=what,
                duplicate=r["sha"] in seen,
                model=r["model"],
                game=r["game"],
                before=f"{name}/frames/{r['before']}",
                after=f"{name}/frames/{r['after']}",
                sha=r["sha"],
                sha_after=r["sha_after"],
                cursor=r["cursor"],
                goal=r["goal"] if valid(r["goal"]) else None,
                action=r["action"],
                sent=r["sent"],
                delta=r["score_delta"],
                done=r["done"],
            )
            rows.append(item)
            seen.add(r["sha"])
            grouped[name, r["game"]].append((r, what))
    assert sources.keys() <= refs
    for fname, select in [
        ("index", lambda x: True),
        (
            "next_gains",
            lambda x: (
                x["split"] == "future" and not x["duplicate"] and x["label"] == "gain"
            ),
        ),
        (
            "review",
            lambda x: (
                x["label"]
                in ("idle", "unchanged", "loss", "review", "planner_review", "not_sent")
            ),
        ),
    ]:
        with (T / (fname + ".jsonl")).open("w") as f:
            for item in rows:
                if select(item):
                    print(json.dumps(item, ensure_ascii=False), file=f)
    out = []
    for (name, g), pairs in grouped.items():
        rs, labels = zip(*pairs)
        c = Counter(labels)
        med = lambda k: round(1000 * statistics.median(r[k] for r in rs))
        out.append(
            dict(
                run=name,
                game=g,
                reader=rs[0]["diagnostics"]["reader"],
                n=len(rs),
                sent=sum(r["sent"] for r in rs),
                empty=sum(r["empty"] for r in rs),
                gain=c["gain"],
                loss=c["loss"],
                unchanged=c["unchanged"],
                cell_changed=c["cell_changed"],
                lane_changed=c["lane_changed"],
                planner_review=c["planner_review"],
                retries=sum(len(r.get("retries", [])) for r in rs),
                plan_ms=med("plan_s"),
                actor_ms=med("actor_s"),
                total_ms=med("elapsed_s"),
                peak=max(r["diagnostics"]["peakGiB"] for r in rs),
            )
        )
    save("autoplay", out)
    print(len(rows), len(seen), Counter(r["label"] for r in rows), len(sources))


if __name__ == "__main__":
    index(sys.argv[1:])
