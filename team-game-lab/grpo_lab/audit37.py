"""独立依据浏览器事件核对可解析性、真实进展、等待及卡住后的恢复。"""

from collections import Counter, defaultdict
import json
import math
import sys
from env37 import HERE, D
from infer37 import TAGS, sha
from recovery37 import proposed, EXTRA, is_idle, SUFFIXES
from judge import score, decode
from cases37 import tasks


def rows(path):
    with path.open() as f:
        return [json.loads(l) for l in f if l.endswith("\n")]


def activity(r):
    return bool(r["expected"]) or r["scene"] in ("scroll", "camera", "aim")


def classify(r):
    reason = score(r, "native")
    if reason == "ok":
        return "hit" if activity(r["scenario"]) else "wait"
    if reason == "idle":
        return "idle"
    if reason == "invalid":
        return "invalid" if activity(r["scenario"]) else "wait_invalid"
    return "wrong" if activity(r["scenario"]) else "unwanted"


def training():
    tr = rows(D / "training.jsonl")
    assert [r["step"] for r in tr] == list(range(1, 33))
    groups = [g for b in tr for g in b["groups"]]
    assert len(groups) == 192 and all(len(g["outcomes"]) == 8 for g in groups)
    return dict(
        groups=len(groups),
        trajectories=len(groups) * 8,
        zero_variance=sum(not g["variance"] for g in groups),
        optimizer_steps=sum(r["updates"] for r in tr),
        peak_gib=max(x["peak"] for x in tr),
        seconds=round(sum(x["sec"] for x in tr), 1),
        outcomes=Counter(k for g in groups for k in g["outcomes"]),
        unique_frames=len({g["frame"] for g in groups}),
    )


def paired(baseline, challenger, outcomes):
    tallies = Counter()
    for a, b in zip(outcomes[baseline], outcomes[challenger], strict=True):
        if a == "hit" and b != "hit":
            tallies["lost"] += 1
        if a != "hit" and b == "hit":
            tallies["gained"] += 1
        if a == "idle":
            tallies["idle_to_" + b] += 1
    x, y = tallies["lost"], tallies["gained"]
    p = min(
        1.0, 2 * sum(math.comb(x + y, i) for i in range(min(x, y) + 1)) / 2 ** (x + y)
    )
    return dict(**tallies, paired_exact_p=round(p, 6))


def audit(partial=False):
    ev = rows(D / "predictions-events.jsonl")
    outputs = rows(D / "predictions.jsonl")
    cases = json.loads((D / "cases.json").read_text())
    spec = json.loads((D / "evaluation.json").read_text())
    assert spec["inputs"] == sha(D / "inputs.json")
    for f, d in spec["files"].items():
        assert sha(D / f) == d
    assert [r["scenario"] for r in cases] == tasks()
    if not partial:
        assert len(ev) == len(outputs) == len(cases) == 132
    tags = TAGS + EXTRA
    grades = defaultdict(list)
    by_scene = defaultdict(lambda: defaultdict(Counter))
    errors = defaultdict(Counter)
    count = Counter()
    menu = json.loads((D / "menu.json").read_text())
    for i, batch in enumerate(ev):
        inp = cases[i]
        s = inp["scenario"]
        assert inp["id"] == outputs[i]["id"]
        assert sha(D / "frames" / (inp["id"] + ".png")) == inp["digest"]
        raw = outputs[i]["raw"]
        variants = proposed(raw, menu.get(inp["id"]))
        fresh = {**raw, **variants}
        assert [r["tag"] for r in batch] == tags
        originals = {}
        count["act" if activity(s) else "wait"] += 1
        for r in batch:
            k = r["tag"]
            assert all(r[j] == v for j, v in inp.items())
            assert r["cmd"] == decode(fresh[k])
            if "shared" in r:
                other = originals[r["shared"]]
                assert all(
                    r[j] == other[j] for j in ("receipt", "cmd", "status", "digest")
                )
            else:
                originals[k] = r
                count["distinct"] += 1
                if r["status"] == "valid":
                    count["valid_distinct"] += 1
            if k in EXTRA and raw[k.split("_")[0] + "_cold"] != fresh[k]:
                assert r["observations"] == 2 and is_idle(
                    decode(raw[k.split("_")[0] + "_cold"])
                )
            outcome = classify(r)
            grades[k].append(outcome)
            by_scene[k][s["scene"]][outcome] += 1
            if outcome not in ("hit", "wait", "idle"):
                errors[k][score(r, "native")] += 1
        # 事后分解仅复用已有回执，选择逻辑不读取场景标签或正确答案。
        for name, fallback in (("rl_menu", "rl_cold"), ("rl_menu_vote", "rl_vote")):
            key = "rl_vision" if inp["id"] in menu else fallback
            pick = next(r for r in batch if r["tag"] == key)
            grade = classify(pick)
            grades[name].append(grade)
            by_scene[name][s["scene"]][grade] += 1
            if grade not in ("hit", "wait", "idle"):
                errors[name][score(pick, "native")] += 1
    if not partial:
        assert count["act"] == 100 and count["wait"] == 32
    results = {k: Counter(v) for k, v in grades.items()}
    for k, c in results.items():
        print(
            k,
            *(
                c[j]
                for j in (
                    "hit",
                    "idle",
                    "wrong",
                    "invalid",
                    "wait",
                    "unwanted",
                    "wait_invalid",
                )
            ),
        )
    if partial:
        return
    stats = dict(
        counts=count,
        results=results,
        errors=errors,
        by_scene=by_scene,
        paired={
            k: paired(
                (
                    "ref_cold"
                    if k.startswith("ref_") or k == "rl_cold"
                    else "sft"
                    if k == "option"
                    else "rl_cold"
                ),
                k,
                grades,
            )
            for k in grades
        },
        # 理想上限只用于解释温度采样的覆盖范围，决策时不可用。
        idle_with_hit={
            p: sum(
                v == "idle" and any(grades[p + "_" + t][i] == "hit" for t in SUFFIXES)
                for i, v in enumerate(grades[p + "_cold"])
            )
            for p in ("ref", "rl")
        },
        training=training(),
        peak_infer_gib=max(o["peak"] for o in outputs),
        config=spec,
    )
    (HERE / "metrics37.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2) + "\n"
    )
    print(count, stats["training"])
    for k in EXTRA + ["rl_cold", "rl_menu", "rl_menu_vote"]:
        print(k, stats["paired"][k])


if __name__ == "__main__":
    audit("--partial" in sys.argv)
