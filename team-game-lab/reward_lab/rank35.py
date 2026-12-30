"""用相同收益表评价所有候选。拒绝不完整、重复或错位的预测。"""

import json, csv
from collections import Counter, defaultdict
from paths34 import HERE
from judge import decode, proxy_score, read_rows
from regions import region_for
from reward import reward, outcome as classify_reward

D = HERE / "round35"
VALUE = {
    "hit": 1.0,
    "wait": 1.0,
    "idle": -0.25,
    "wrong": -1.0,
    "invalid": -1.0,
    "false": -1.0,
}


def outcome(is_action, reason):
    if reason in ("ok", "match"):
        return "hit" if is_action else "wait"
    if not is_action:
        return "false"
    if reason == "invalid":
        return "invalid"
    if reason == "idle":
        return "idle"
    return "wrong"


def stats(count):
    return dict(
        **{k: count[k] for k in VALUE},
        n=sum(count.values()),
        utility=sum(count[k] * s for k, s in VALUE.items()),
    )


def rank_key(row):
    return (
        -row["utility"],
        -row["hit"],
        row["false"],
        row["wrong"] + row["invalid"],
        row["tag"],
    )


def table(groups, where=None):
    rows = []
    for tag, c in groups.items():
        name = tag.split("s")[0]
        if name.startswith("r35"):
            conf = json.loads((HERE / "search35" / (tag + ".json")).read_text())[
                "chosen"
            ]
            prices = conf["cost"]
        else:
            prices = ["", "", ""]
        rows.append(
            dict(
                tag=tag,
                idle_price=prices[0],
                wrong_price=prices[1],
                false_price=prices[2],
                **stats(c),
            )
        )
    rows.sort(key=rank_key)
    if where:
        with (D / (where + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
    return rows


def read_predictions(name, expected_size=None):
    out = defaultdict(dict)
    for r in read_rows(HERE / (name + ".jsonl")):
        if r["id"] in out[r["tag"]]:
            raise ValueError("duplicate")
        out[r["tag"]][r["id"]] = r["raw"]
    if not out or len({tuple(sorted(x)) for x in out.values()}) != 1:
        raise ValueError("unaligned")
    if expected_size is not None and len(next(iter(out.values()))) != expected_size:
        raise ValueError("missing")
    return out


def labeled(name, n):
    mapping = {
        r["id"]: r
        for r in json.loads((HERE / "manifest.json").read_text())
        if r["split"] == "valid"
    }
    groups = defaultdict(Counter)
    for tag, items in read_predictions(name, n).items():
        for i, raw in items.items():
            r = mapping[i]
            v = reward(r["action"], raw, region=region_for(r))
            why = classify_reward(v, raw)
            groups[tag][outcome(r["active"], why)] += 1
    return groups


def active(s):
    return bool(s["expected"]) or s["scene"] in ("scroll", "camera", "aim")


def select(refine=False):
    a = labeled("dev35", 48)
    b = defaultdict(Counter)
    cases = {r["id"]: r["scenario"] for r in json.loads((D / "dev.json").read_text())}
    for t, items in read_predictions("menuDev35", 40).items():
        for i, raw in items.items():
            s = cases[i]
            reason = proxy_score(s, decode(raw))
            b[t][outcome(active(s), reason)] += 1
    if refine:
        a.update(labeled("dev35x", 48))
        for t, items in read_predictions("menuDev35x", 40).items():
            for i, raw in items.items():
                s = cases[i]
                reason = proxy_score(s, decode(raw))
                b[t][outcome(active(s), reason)] += 1
    if set(a) != set(b) or len(a) != (42 if refine else 30):
        raise ValueError("models")
    rows = table({t: a[t] + b[t] for t in a}, "all" if refine else "grid")
    table(a, "initial")
    table(b, "browser_dev")
    chosen = [r["tag"] for r in rows if r["tag"].startswith("r35_")][:3]
    print("shortlist", chosen)
    (D / ("finalists.json" if refine else "shortlist.json")).write_text(
        json.dumps(chosen)
    )
    for r in rows[:6]:
        print(r)


if __name__ == "__main__":
    import sys

    select("--refine" in sys.argv)
