"""对照冻结输入、浏览器回执、真实动作参考和训练清单，生成逐组汇总。"""

import hashlib, json, zipfile
from collections import Counter, defaultdict
from pathlib import Path
from paths34 import HERE, SOURCE
from replay34 import get_cases, read_batches, score
from judge import decode, compare, load_cases
from reward import reward, IDLE

TAGS = ("base", "control", "reward", "balanced")


def audit_split():
    with zipfile.ZipFile(SOURCE / "scope33/snapshot/evaluation.zip") as archive:
        block = {Path(n).stem for n in archive.namelist() if n.endswith(".png")}
        rgb = {
            r["detail"]["original_rgb"]
            for r in map(json.loads, archive.open("evaluation.jsonl"))
            if r["domain"] == "reference"
        }
    old = json.loads((SOURCE / "scale28/full.json").read_text())
    known = {r["frame"]: r["digest"] for r in old}
    splits = defaultdict(set)
    counts = Counter()
    pairs = set()
    for r in json.loads((HERE / "manifest.json").read_text()):
        sha = hashlib.sha256(Path(r["frame"]).read_bytes()).hexdigest()
        if sha != r["sha256"] or sha in block or known.get(r["frame"]) in rgb:
            raise ValueError("frame overlap or change")
        if (sha, r["goal"]) in pairs:
            raise ValueError("duplicate")
        pairs.add((sha, r["goal"]))
        if (reward(r["action"], IDLE) < 0) != r["active"]:
            raise ValueError("idle label")
        splits[r["split"]].add(sha)
        counts[r["split"] + ("/act" if r["active"] else "/wait")] += 1
    if splits["train"] & splits["valid"]:
        raise ValueError("shared dev frame")
    return dict(
        counts=counts,
        frames={k: len(v) for k, v in splits.items()},
        blocked=len(block),
        reference_rgb=len(rgb),
    )


def summarize():
    data = audit_split()
    cases = load_cases(SOURCE / "scope33/snapshot/evaluation.jsonl")
    pred = {}
    for r in map(json.loads, (HERE / "test.jsonl").open()):
        key = (r["id"], r["tag"])
        if key in pred:
            raise ValueError("duplicate output")
        pred[key] = decode(r["raw"])
    if pred.keys() != {(i, t) for i in cases for t in TAGS}:
        raise ValueError("wrong prediction set")
    counts = {tag: defaultdict(Counter) for tag in TAGS}
    browser = get_cases()
    for item, batch in zip(
        browser, read_batches(HERE / "test-events.jsonl"), strict=True
    ):
        if [r["tag"] for r in batch] != list(TAGS):
            raise ValueError("wrong model order")
        for r in batch:
            if (
                any(r[k] != v for k, v in item.items())
                or pred[r["id"], r["tag"]] != r["cmd"]
            ):
                raise ValueError("unexpected input")
            row = cases[r["id"]]
            action = row["detail"]["requires_action"]
            key = "act" if action else "wait"
            status = score(r, "native")
            counts[r["tag"]][key][status] += 1
            counts[r["tag"]][row["domain"] + "_" + key][status] += 1
    for uid, row in cases.items():
        if row["domain"] != "reference":
            continue
        for tag in TAGS:
            counts[tag]["reference"][
                compare(pred[uid, tag], row["detail"]["reference"])
            ] += 1
    for tag in TAGS:
        # 强制列出退步。中性等待必须通过，不能以少出空包换上线。
        result = counts[tag]

        def wrong(c):
            return sum(c.values()) - c["ok"] - c["idle"]

        result["metrics"] = dict(
            correct=result["act"]["ok"],
            idle=result["act"]["idle"],
            wrong_or_invalid=wrong(result["act"]),
            wait=result["wait"]["ok"],
            menu=result["menus_act"]["ok"],
            reference=result["reference"]["match"],
        )
        result["regressions"] = [
            k
            for k in ("wait", "menu", "reference")
            if result["metrics"][k] < counts["base"]["metrics"][k]
        ]
        if wrong(result["act"]) > wrong(counts["base"]["act"]):
            result["regressions"].append("wrong_or_invalid")
    data["runs"] = counts
    return data


if __name__ == "__main__":
    print(json.dumps(summarize(), ensure_ascii=False, indent=2))
