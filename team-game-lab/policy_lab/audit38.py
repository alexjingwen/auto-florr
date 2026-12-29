"""只读所有预测、输入、回执。核对分支，区分漏动、非法动作和等待。"""

from collections import Counter, defaultdict
import json, sys, statistics, math
from env38 import D, HERE
from policies38 import TAGS, tables, fast_agreement
from data38 import root, read, store, digest, inputs
from judge import score, decode, compare, proxy_score
from audit37 import classify, paired
from lab36 import NOVEL


def points(c):
    # 正确操作优先，错误高于静止的代价，正常等待单独记分。
    return round(
        2 * c["hit"]
        + c["wait"]
        - c["idle"]
        - 1.2 * c["wrong"]
        - 1.6 * c["invalid"]
        - 2 * (c["unwanted"] + c["wait_invalid"]),
        3,
    )


def verify(which):
    d = root(which)
    cases = json.loads((d / "cases.json").read_text())
    assert len(cases) == dict(dev=40, blind=150, cross=32)[which]
    if which == "blind":
        from blind38 import tasks

        assert [r["scenario"] for r in cases] == tasks()
    for r, (uid, img, goal) in zip(cases, inputs(which), strict=True):
        assert (
            r["id"] == uid
            and r["digest"] == digest(img)
            and r.get("scenario", r)["goal"] == goal
        )
    rows = read(d / "predictions.jsonl")
    assert list(tables(which)) == rows and len(rows) == len(cases)
    vision = read(d / "factor.jsonl")
    back = read(d / "backbone.jsonl")
    assert [r["id"] for r in vision] == [r["id"] for r in cases]
    stats = dict(
        samples=len(cases),
        inputs=digest(d / "inputs.json"),
        branch=Counter(r["branch"] for r in vision),
        peak_mlx_gib=round(max(r["peak"] for r in back), 3),
        grpo_median=round(statistics.median(r["seconds"] for r in back), 3),
        vision_median=round(statistics.median(r["latency"] for r in vision), 3),
        vision_p95=round(
            sorted(v["latency"] for v in vision)[math.ceil(0.95 * len(vision)) - 1], 3
        ),
        grpo_p95=round(
            sorted(v["seconds"] for v in back)[math.ceil(0.95 * len(back)) - 1], 3
        ),
        agreed=sum(
            fast_agreement(r["raw"]) and m["branch"] == "planner"
            for r, m in zip(rows, vision, strict=True)
        ),
    )
    return d, cases, rows, stats


def report(which):
    d, cases, rows, stats = verify(which)
    receipts = read(d / "predictions-events.jsonl")
    grades = defaultdict(list)
    by_scene = defaultdict(lambda: defaultdict(Counter))
    errors = defaultdict(Counter)
    count = Counter()
    for case, row, batch in zip(cases, rows, receipts, strict=True):
        assert list(row["raw"]) == TAGS and [r["tag"] for r in batch] == TAGS
        seen = {}
        for r in batch:
            tag = r["tag"]
            assert all(r[k] == v for k, v in case.items())
            assert r["cmd"] == decode(row["raw"][tag])
            if "shared" in r:
                other = seen[r["shared"]]
                assert all(
                    r[k] == other[k]
                    for k in ("digest", "receipt", "cmd", "status", "observations")
                )
            else:
                seen[tag] = r
                count[r["status"]] += 1
            g = classify(r)
            grades[tag].append(g)
            s = case["scenario"]
            group = s["scene"]
            if group.startswith("menu") and s["icon"] in NOVEL:
                group = "extended_" + group
            by_scene[tag][group][g] += 1
            if g not in ("hit", "wait", "idle"):
                errors[tag][score(r, "native")] += 1
    results = {k: Counter(v) for k, v in grades.items()}
    for c in results.values():
        assert c["hit"] + c["idle"] + c["wrong"] + c["invalid"] == (
            109 if which == "blind" else 28
        )
    stats.update(
        results=results,
        points={k: points(v) for k, v in results.items()},
        by_scene=by_scene,
        errors=errors,
        distinct=count,
        paired_vs_grpo={k: paired("grpo", k, grades) for k in TAGS},
    )
    for tally in stats["paired_vs_grpo"].values():
        if tally["paired_exact_p"] == 0:
            lost, gained = tally.get("lost", 0), tally.get("gained", 0)
            tally["paired_exact_p"] = (
                2
                * sum(math.comb(lost + gained, i) for i in range(1 + min(lost, gained)))
                / 2 ** (lost + gained)
            )
    for k, c in results.items():
        print(which, k, c, points(c), flush=True)
    if which == "dev":
        # 区分提示方案探索与同一输入下的浏览器对照。
        stats["first_prompt_proxy"] = Counter(
            proxy_score(c["scenario"], decode(v["raw"]))
            for c, v in zip(cases, read(d / "proposal.jsonl"), strict=True)
        )
    return stats


def selection(dev):
    winners = [t for t in TAGS if dev["points"][t] == max(dev["points"].values())]
    # 并列优先无需动作主干、始终独立转录的方案。
    choice = "visual" if "visual" in winners else winners[0]
    return dict(
        pick=choice,
        ties=winners,
        points=dev["points"],
        inputs=dev["inputs"],
        weights={
            p.name: digest(p) for p in sorted(D.glob("*.npz")) if "trial" not in p.name
        },
        code={
            f: digest(HERE / f)
            for f in (
                "policies38.py",
                "proposal38.py",
                "factor38.py",
                "pref38.py",
                "retrieve38.py",
                "backbone38.py",
                "blind38.py",
            )
        },
    )


def historical():
    d, cases, rows, stats = verify("cross")
    scores = defaultdict(Counter)
    groups = defaultdict(lambda: defaultdict(Counter))
    for c, r in zip(cases, rows, strict=True):
        assert c["id"] == r["id"]
        for k, raw in r["raw"].items():
            outcome = compare(decode(raw), c["reference"])
            scores[k][outcome] += 1
            groups[k][c["game"]][outcome] += 1
    stats.update(scores=scores, by_game=groups)
    for k, v in scores.items():
        print("historical", k, v)
    return stats


def run(lock=False):
    dev = report("dev")
    pick = selection(dev)
    if lock:
        assert not (root("blind") / "factor.jsonl").exists()
        store(D / "frozen.json", pick)
        print("frozen", pick["pick"], pick["ties"])
        return
    assert json.loads((D / "frozen.json").read_text()) == pick
    test = report("blind")
    cross = historical()
    (HERE / "metrics38.json").write_text(
        json.dumps(
            dict(selection=pick, dev=dev, blind=test, cross=cross),
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    run("--freeze" in sys.argv)
