"""对八个游戏的旧轨迹抽样复核。参考动作只在推理完成后用于比较。"""

import json
from pathlib import Path
from collections import Counter, defaultdict
from env37 import HERE, D, ARTIFACTS
from infer37 import sha
from judge import compare, decode

TEMPS = [0.0, 0.70, 1.0, 1.15, 1.35, 1.60]


def compare_all(rows, predicted):
    results = {}
    for i, name in enumerate(("ref", "rl")):
        stats = {}
        for j, t in enumerate(TEMPS):
            rounds = []
            for rep in range(3 if j else 1):
                k = 1 + (j - 1) * 3 + rep if j else 0
                overall = Counter()
                group = defaultdict(Counter)
                for r, p in zip(rows, predicted, strict=True):
                    assert r["id"] == p["id"]
                    reason = compare(decode(p[name][k]), r["reference"])
                    overall[reason] += 1
                    group[r["game"]][reason] += 1
                rounds.append(dict(all=overall, by_game=group))
            stats[str(t)] = rounds
        results[name] = stats
    return results


def run():
    data = json.loads((ARTIFACTS / "round35/cross.json").read_text())
    path = D / "cross.jsonl"
    done = (
        [json.loads(line) for line in path.read_text().splitlines()]
        if path.exists()
        else []
    )
    assert [r["id"] for r in done] == [r["id"] for r in data[: len(done)]]
    if len(done) != len(data):
        from native37 import Actor, mx

        actor = Actor()
        ab = mx.load(str(D / "grpo32.safetensors"))
        temps = [0.0] + [t for t in TEMPS[1:] for _ in range(3)]
        n = len(temps)
        for i, r in enumerate(data):
            if i < len(done):
                continue
            png = Path(r["frame"])
            assert sha(png) == r["digest"]
            out, _, _ = actor.decode_group(
                png, r["goal"], temps * 2, 378000 + i, [None] * n + [ab] * n, paired=n
            )
            item = dict(
                id=r["id"],
                ref=out[:n],
                rl=out[n:],
                peak=round(mx.get_peak_memory() / 2**30, 3),
            )
            with path.open("a") as f:
                print(json.dumps(item), file=f)
            done.append(item)
            print(i + 1, item["peak"], flush=True)
    stats = compare_all(data, done)
    report = {"games": dict(Counter(r["game"] for r in data)), "scores": {}}
    for model, entries in stats.items():
        report["scores"][model] = {}
        for t, rounds in entries.items():
            summary = [dict(r["all"]) for r in rounds]
            report["scores"][model][t] = summary
            print(model, t, [q.get("match", 0) for q in summary])
    report["cold_by_game"] = {k: d["0.0"][0]["by_game"] for k, d in stats.items()}
    (HERE / "transfer37.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    run()
