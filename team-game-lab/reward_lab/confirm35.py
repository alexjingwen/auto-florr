"""独立于开发题首轮排名，在剩余开发帧比较复训种子的稳定性，然后锁定盲测模型。"""

import json, statistics, hashlib
from rank35 import D, HERE, labeled, table


def tags():
    names = json.loads((D / "finalists.json").read_text()) + ["r35control"]
    return ["base", "balanced"] + [n + s for n in names for s in ("", "s3561", "s3593")]


def lock():
    rows = table(labeled("confirm35", 127), "confirm")
    if set(r["tag"] for r in rows) != set(tags()):
        raise ValueError("incomplete models")
    initial = json.loads((D / "finalists.json").read_text())
    scores = []
    for name in initial + ["r35control", "base", "balanced"]:
        group = [r for r in rows if r["tag"].split("s")[0] == name or r["tag"] == name]

        # 这组只有 13 张等待题，统一以 70% 操作、30% 等待作分层平均。
        def normalized(r):
            a = r["hit"] + r["idle"] + r["wrong"] + r["invalid"]
            w = r["wait"] + r["false"]
            assert a == 114 and w == 13
            return (
                0.7 * (r["hit"] - 0.25 * r["idle"] - r["wrong"] - r["invalid"]) / a
                + 0.3 * (r["wait"] - r["false"]) / w
            )

        values = [normalized(r) for r in group]
        scores.append(
            dict(
                name=name,
                mean=statistics.mean(values),
                sd=statistics.pstdev(values),
                worst=min(values),
                hits=[r["hit"] for r in group],
                wait=[r["wait"] for r in group],
            )
        )
    scores.sort(key=lambda r: (-r["mean"], r["sd"], r["name"]))
    name = next(r["name"] for r in scores if r["name"] in initial)
    chosen = ["base", "balanced", "r35control", name] + [
        t for t in initial if t != name
    ]
    record = dict(
        ranking=scores,
        preselected=name,
        tags=chosen,
        hashes={
            t: hashlib.sha256((HERE / (t + ".safetensors")).read_bytes()).hexdigest()
            for t in chosen
            if t != "base"
        },
    )
    path = D / "locked.json"
    if path.exists() and json.loads(path.read_text()) != record:
        raise ValueError("refusing to alter locked models")
    path.write_text(json.dumps(record, indent=2))
    print(name, chosen)
    print(scores)


if __name__ == "__main__":
    import sys

    if "--tags" in sys.argv:
        print(*tags())
    else:
        lock()
