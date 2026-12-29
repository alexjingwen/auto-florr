"""边界试验和前三项的复训结果采用同一判据，锁定后才打开测试集。"""

import json, statistics, hashlib, sys
from paths34 import HERE
from rank35 import (
    D,
    read_predictions,
    active,
    decode,
    proxy_score,
    table,
    outcome,
    labeled,
)
from collections import Counter, defaultdict


def preliminary():
    a = {}
    b = defaultdict(Counter)
    scenes = {r["id"]: r["scenario"] for r in json.loads((D / "dev.json").read_text())}
    for ending in ("", "x", "y"):
        a.update(labeled("dev35" + ending, 48))
        for t, items in read_predictions("menuDev35" + ending, 40).items():
            for i, raw in items.items():
                s = scenes[i]
                reason = proxy_score(s, decode(raw))
                b[t][outcome(active(s), reason)] += 1
    assert len(a) == 55 and set(a) == set(b)
    rows = table({t: a[t] + b[t] for t in a}, "search")
    tag = next(r["tag"] for r in rows if r["tag"].startswith("r35_y"))
    print(tag)


def edge_repeats(tag):
    from limit35 import edge
    import sweep35 as s

    if tag not in dict(edge()):
        raise ValueError("not an edge model")
    s.os.umask(0o077)
    s.guard(True)
    s.mx.set_memory_limit(7 * 2**30)
    s.mx.set_cache_limit(220 * 2**20)
    rows = json.loads((HERE / "manifest.json").read_text())
    ids, shape, cache = s.base.prepare(rows)
    pool, batches, dev = s.setup(rows, cache)
    del cache
    s.mx.clear_cache()
    for seed in (3561, 3593):
        name = tag + "s" + str(seed)
        if not (s.OUT / (name + ".json")).exists():
            s.train(name, dict(edge())[tag], ids, shape, pool, batches, dev, seed)


def stratified(r):
    n = r["hit"] + r["idle"] + r["wrong"] + r["invalid"]
    w = r["wait"] + r["false"]
    if (n, w) != (114, 13):
        raise ValueError("missing development rows")
    return (
        0.7 * (r["hit"] - 0.25 * r["idle"] - r["wrong"] - r["invalid"]) / n
        + 0.3 * (r["wait"] - r["false"]) / w
    )


def lock():
    old = json.loads((D / "finalists.json").read_text())
    groups = labeled("confirm35", 127)
    extra = labeled("edgeValidate35", 127)
    assert len(groups) == 14 and len(extra) == 3
    groups.update(extra)
    rows = table(groups, "replications")
    boundary = next(t for t in extra if "s" not in t)
    summary = []
    for tag in old + [boundary, "r35control", "balanced", "base"]:
        sub = [r for r in rows if r["tag"] in (tag, tag + "s3561", tag + "s3593")]
        assert len(sub) == (3 if tag.startswith("r35") else 1)
        vals = [stratified(r) for r in sub]
        summary.append(
            dict(
                tag=tag,
                mean=statistics.mean(vals),
                sd=statistics.pstdev(vals),
                minimum=min(vals),
                maximum=max(vals),
                cost=[sub[0][k + "_price"] for k in ("idle", "wrong", "false")],
            )
        )
    summary.sort(key=lambda r: (-r["mean"], r["sd"], r["tag"]))
    order = [s["tag"] for s in summary if s["tag"] in old + [boundary]]
    tags = ["base", "balanced", "r35control", *order]
    hashes = {
        t: hashlib.sha256((HERE / (t + ".safetensors")).read_bytes()).hexdigest()
        for t in tags
        if t != "base"
    }
    record = dict(ranking=summary, preselected=order[0], tags=tags, hashes=hashes)
    dest = D / "selection.json"
    if dest.exists() and json.loads(dest.read_text()) != record:
        raise ValueError("selection changed")
    dest.write_text(json.dumps(record, indent=2))
    print(*tags)


if __name__ == "__main__":
    if sys.argv[1] == "rank":
        preliminary()
    elif sys.argv[1] == "train":
        edge_repeats(sys.argv[2])
    elif sys.argv[1] == "lock":
        lock()
    else:
        raise ValueError("mode")
