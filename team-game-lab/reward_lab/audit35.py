"""独立重算逐题结果和配对差异，浏览器试场只使用实际事件。"""

from collections import Counter, defaultdict
import argparse, hashlib, json, random
from pathlib import Path
from rank35 import D, HERE, VALUE, read_predictions, active, outcome, table
from judge import score, decode, compare
from replay34 import read_batches


def frozen(phase):
    record = json.loads((D / "selection.json").read_text())
    spec = json.loads((D / (phase + ".lock.json")).read_text())
    if spec["weights"] != record["hashes"] or spec["models"] != record["tags"]:
        raise ValueError("model drift")
    for tag, digest in record["hashes"].items():
        if (
            hashlib.sha256((HERE / (tag + ".safetensors")).read_bytes()).hexdigest()
            != digest
        ):
            raise ValueError("checkpoint")
    return record, spec


def browser():
    record, spec = frozen("blind35")
    tags = record["tags"]
    preds = read_predictions("blind35", 132)
    if set(preds) != set(tags):
        raise ValueError("model mismatch")
    cases = json.loads((D / "test.json").read_text())
    receipts = read_batches(HERE / "blind35-events.jsonl")
    trials = []
    for item, log, signed in zip(cases, receipts, spec["inputs"], strict=True):
        uid = item["id"]
        s = item["scenario"]
        f = D / (str(s["seed"]) + ".png")
        if [uid, item["digest"], s["goal"]] != signed or hashlib.sha256(
            f.read_bytes()
        ).hexdigest() != item["digest"]:
            raise ValueError("input")
        if [r["tag"] for r in log] != tags:
            raise ValueError("missing model")
        for r in log:
            if any(r[k] != v for k, v in item.items()) or r["cmd"] != decode(
                preds[r["tag"]][uid]
            ):
                raise ValueError("receipt mismatch")
            reason = score(r, "native")
            if r["status"] == "error":
                raise ValueError("driver error " + r.get("err", ""))
            requires = active(s)
            trials.append(
                dict(
                    id=uid,
                    tag=r["tag"],
                    scene=s["scene"],
                    cluster=("menu/" + s["icon"])
                    if s["scene"].startswith("menu")
                    else s["scene"],
                    act=requires,
                    outcome=outcome(requires, reason),
                    reason=reason,
                )
            )
    if len(cases) != 132 or sum(active(c["scenario"]) for c in cases) != 100:
        raise ValueError("coverage")
    return trials


def history():
    record, spec = frozen("transfer35")
    preds = read_predictions("transfer35", 32)
    rows = json.loads((D / "cross.json").read_text())
    if set(preds) != set(record["tags"]) or Counter(r["game"] for r in rows) != Counter(
        {
            g: 4
            for g in (
                "target",
                "dock",
                "mine",
                "coord",
                "lights",
                "runner",
                "mc",
                "florr",
            )
        }
    ):
        raise ValueError("coverage")
    trials = []
    for r, signed in zip(rows, spec["inputs"], strict=True):
        uid = r["id"]
        if (
            signed != [uid, r["digest"], r["goal"]]
            or hashlib.sha256(Path(r["frame"]).read_bytes()).hexdigest() != r["digest"]
        ):
            raise ValueError("history")
        if compare(r["reference"], r["reference"]) != "match":
            raise ValueError("bad reference")
        for tag, pred in preds.items():
            why = compare(decode(pred[uid]), r["reference"])
            trials.append(
                dict(
                    id=uid,
                    tag=tag,
                    scene=r["game"],
                    cluster=r["game"],
                    act=True,
                    outcome=outcome(True, why),
                    reason=why,
                )
            )
    return trials


def summarize(rows, phase):
    group = defaultdict(Counter)
    scenes = defaultdict(lambda: defaultdict(Counter))
    for r in rows:
        t = r["tag"]
        k = r["outcome"]
        group[t][k] += 1
        scenes[t][r["scene"]][k] += 1
    section = table(group, phase)
    (D / (phase + "-scenes.json")).write_text(
        json.dumps(scenes, indent=2, ensure_ascii=False)
    )
    return section


def paired(rows, left, right):
    a = {r["id"]: r for r in rows if r["tag"] == left}
    b = {r["id"]: r for r in rows if r["tag"] == right}
    if not a or set(a) != set(b):
        raise ValueError("unpaired")
    clusters = defaultdict(list)
    wins = losses = 0
    for uid, u in a.items():
        v = b[uid]
        x = VALUE[u["outcome"]]
        y = VALUE[v["outcome"]]
        wins += x == 1 and y != 1
        losses += x != 1 and y == 1
        clusters[u["cluster"]].append(x - y)
    # 同一动作的不同表述、同词正反题整组重采样，区间仅作敏感性参考。
    rng = random.Random(350911)
    parts = [(sum(values), len(values)) for values in clusters.values()]
    samples = []
    for _ in range(5000):
        total, size = map(sum, zip(*rng.choices(parts, k=len(parts))))
        samples.append(total / size)
    samples.sort()
    return dict(
        models=[left, right],
        n=len(a),
        clusters=len(parts),
        gained=wins,
        lost=losses,
        delta=sum(p[0] for p in parts) / len(a),
        interval=[samples[125], samples[4874]],
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser-only", action="store_true")
    args = parser.parse_args()
    lock = json.loads((D / "selection.json").read_text())
    chosen = lock["preselected"]
    out = {}
    for phase, fn in [("browser", browser), ("history", history)]:
        if phase == "history" and args.browser_only:
            continue
        rows = fn()
        out[phase] = dict(
            summary=summarize(rows, phase),
            paired=[
                paired(rows, chosen, k) for k in ("base", "balanced", "r35control")
            ],
        )
        print(phase, chosen, out[phase]["paired"][0])
    (D / ("report-browser.json" if args.browser_only else "report.json")).write_text(
        json.dumps(out, indent=2)
    )


if __name__ == "__main__":
    main()
