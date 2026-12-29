"""复核搜索、输入、回执和多步实测，输出只含统计和检查点摘要的压缩包。"""

import json, hashlib, zipfile
from collections import Counter
from paths34 import HERE
from rank35 import D, read_predictions
from audit35 import browser, history, paired, summarize
import track35


def experiments():
    snapshots = {}
    for path in sorted((HERE / "search35").glob("r35*.json")):
        meta = json.loads(path.read_text())
        record = meta["chosen"]
        tag = record["tag"]
        if tag != path.stem or tag in snapshots:
            raise ValueError("duplicate trial")
        if (
            len(meta["history"]) != 24
            or min(meta["history"], key=lambda x: x["metric"]) != record
        ):
            raise ValueError("selection")
        if (
            hashlib.sha256((HERE / (tag + ".safetensors")).read_bytes()).hexdigest()
            != meta["sha"]
        ):
            raise ValueError("weights")
        snapshots[tag] = dict(
            seed=record["seed"],
            cost=record["cost"],
            epoch=record["epoch"],
            sha256=meta["sha"],
        )
    if len({tuple(x["cost"]) for x in snapshots.values()}) != 53:
        raise ValueError("grid incomplete")
    return snapshots


def coverage():
    pools = []
    for name in ("dev35", "dev35x", "dev35y", "confirm35", "edgeValidate35"):
        rows = read_predictions(name)
        pools.append(set(next(iter(rows.values()))))
    valid = {
        r["id"]
        for r in json.loads((HERE / "manifest.json").read_text())
        if r["split"] == "valid"
    }
    if not (
        pools[0] == pools[1] == pools[2]
        and pools[3] == pools[4]
        and pools[0].isdisjoint(pools[3])
        and pools[0] | pools[3] == valid
    ):
        raise ValueError("development overlap")
    goal_sets = []
    block = {r["sha256"] for r in json.loads((HERE / "manifest.json").read_text())}
    for split in ("dev", "test", "cross"):
        inputs = json.loads((D / (split + ".json")).read_text())
        for r in inputs:
            if r["digest"] in block:
                raise ValueError("image overlap")
            block.add(r["digest"])
        if split != "cross":
            goal_sets.append({r["scenario"]["goal"] for r in inputs})
    if not goal_sets[0].isdisjoint(goal_sets[1]):
        raise ValueError("duplicated goal")
    manifest = json.loads((HERE / "manifest.json").read_text())
    frames = {r["id"]: r["sha256"] for r in manifest}
    dev1, dev2 = ({frames[i] for i in pool} for pool in [pools[0], pools[3]])
    train = {r["sha256"] for r in manifest if r["split"] == "train"}
    if (dev1 | dev2) & train:
        raise ValueError("train/validation overlap")
    return dict(
        records=len(valid),
        first=len(dev1),
        second=len(dev2),
        shared=len(dev1 & dev2),
        unique=len(dev1 | dev2),
    )


def multi(tag, model):
    rows = []
    entries = track35.select(18)
    dest = HERE / "track35" / (tag + "-6")
    previous = read_predictions("blind35", 132).get(tag)
    same = 0
    for item in entries:
        r = json.loads((dest / (item["id"] + ".json")).read_text())
        track35.validate(r, item, tag, 6, model)
        if r["steps"][0]["input"] != item["digest"]:
            raise ValueError("first image")
        if previous is not None:
            same += previous[item["id"]] == r["steps"][0]["raw"]
        for step in r["steps"][1:]:
            data = (dest / (step["input"] + ".png")).read_bytes()
            if hashlib.sha256(data).hexdigest() != step["input"]:
                raise ValueError("changed frame")
        rows.append(r)
    res = track35.summarize(rows)
    res["matching_first_packets"] = same if previous else None
    res["details"] = [
        dict(
            label=r["scenario"]["icon"],
            kind=r["scenario"]["scene"],
            steps=len(r["steps"]),
            last=r["steps"][-1]["status"],
            hit=r["steps"][-1]["hit"],
        )
        for r in rows
    ]
    return res


def sensitivity(rows):
    # 复用已封存回执，改变总分口径只作描述，不再选择模型。
    details = []
    for price in (0.0, 0.25, 0.5, 0.75, 1.0):
        for r in rows:
            v = (
                r["hit"]
                + r["wait"]
                - price * r["idle"]
                - r["wrong"]
                - r["invalid"]
                - r["false"]
            )
            details.append(dict(idle_cost=price, tag=r["tag"], total=v))
    return details


def analyze():
    lock = json.loads((D / "selection.json").read_text())
    chosen = lock["preselected"]
    records = experiments()
    out = dict(coverage=coverage(), runs=len(records), trial_summary=records)
    for name, fn in [("browser", browser), ("history", history)]:
        trials = fn()
        res = summarize(trials, name)
        out[name + "_wait_reasons"] = {
            tag: dict(
                Counter(r["reason"] for r in trials if r["tag"] == tag and not r["act"])
            )
            for tag in lock["tags"]
        }
        out[name] = dict(
            summary=res,
            paired=[
                paired(trials, chosen, tag)
                for tag in ("base", "balanced", "r35control")
            ],
            sensitivity=sensitivity(res),
        )
    out["track"] = {t: multi(t, lock["hashes"].get(t, "base")) for t in lock["tags"]}
    out["track"]["r35_18"] = multi("r35_18", records["r35_18"]["sha256"])
    (D / "evidence.json").write_text(json.dumps(out, ensure_ascii=False, indent=2))
    from view35 import build

    build()
    names = [
        "comparison.html",
        "evidence.json",
        "search.csv",
        "selection.json",
        "replications.csv",
        "browser.csv",
        "browser-scenes.json",
        "history.csv",
        "history-scenes.json",
    ]
    with zipfile.ZipFile(D / "metrics.zip", "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name in names:
            z.write(D / name, name)
    with zipfile.ZipFile(D / "metrics.zip") as z:
        if z.testzip() is not None:
            raise ValueError("bad archive")
    print(
        chosen,
        out["runs"],
        {
            k: {a: b for a, b in v.items() if a != "details"}
            for k, v in out["track"].items()
        },
    )


if __name__ == "__main__":
    analyze()
