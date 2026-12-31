"""Offline diagnostic only. No action selection, coordinates, model calls, or live writes."""

import csv, collections, json, sys
from pathlib import Path
from functools import lru_cache


def coverage(text, terms):
    occupied = set()
    for word in sorted(set(terms), key=lambda t: (-len(t), t)):
        if len(word) < 2:
            continue
        offset = text.find(word)
        if offset < 0:
            continue
        occupied.update(range(offset, offset + len(word)))
    return round(len(occupied) / max(1, len(text)), 6)


def reorder(recorded, candidates, weight):
    positions = [i for i, k in enumerate(recorded) if k in candidates]
    if not positions or not weight:
        return list(recorded)
    output = list(recorded)
    rank = {k: i for i, k in enumerate(candidates)}

    # Keep every original slot unless a candidate can beat it using only condition coverage.
    def key(k):
        return (int(k in recorded) + weight * candidates[k], -rank[k])

    chosen = sorted(candidates, key=key, reverse=True)[: len(positions)]
    additions = iter(k for k in chosen if k not in recorded)
    for i in positions:
        if recorded[i] not in chosen:
            output[i] = next(additions)
    assert len(set(output)) == len(recorded) and all(
        a == b or a in candidates for a, b in zip(recorded, output)
    )
    return output


def export(db, dst):
    import track, game_knowledge, strategy53, retrieve56

    snap = game_knowledge.snapshot("minecraft", db)
    assert snap["version"] == 46

    @lru_cache(maxsize=1024)
    def candidates(items):
        query = retrieve56.names(dict(inventory=[(k, 1) for k in items]))
        terms = query.split()
        group = [
            n
            for n in snap["nodes"].values()
            if any(t in n["condition"] for t in terms if len(t) > 1)
        ]
        return {
            n["id"]: coverage(n["condition"], terms)
            for n in strategy53.rank(group, query, len(group))
        }

    rr = track.read()
    a = track.boundaries(rr)
    plans = collections.Counter()
    for r in rr[a[0] : a[3]]:
        if r.get("plannerSeconds") is None or r["roles"]["A"].get("urgent"):
            continue
        assert r["kbVersion"]["version"] == 46
        pre = r["preInventory"]["A"]
        row = dict(
            nodes=r["strategyNodes"],
            candidates=list(
                candidates(tuple(sorted(k for k, n in pre.items() if n))).items()
            ),
        )
        plans[json.dumps(row, ensure_ascii=False)] += 1
    dst.write_text(
        json.dumps(
            [dict(json.loads(k), count=v) for k, v in plans.items()],
            indent=2,
            ensure_ascii=False,
        )
    )


def audit(root):
    by_run = {}
    for k, sub in zip("ABCD", ["results", "effects", "recovery", "context"]):
        p = root / sub
        if not (p / "candidate_groups.json").exists():
            continue
        groups = json.loads((p / "candidate_groups.json").read_text())
        with (p / "nodes.csv").open() as f:
            seen = collections.Counter(r["node_ids"] for r in csv.DictReader(f))
        observed = collections.Counter()
        for g in groups:
            observed[" ".join(g["nodes"])] += g["count"]
        assert observed == seen
        out = {}
        for w in [0, 3, 5, 8]:
            hits = collections.Counter()
            avail = collections.Counter()
            replaced = 0
            for g in groups:
                before = g["nodes"]
                c = dict(g["candidates"])
                n = g["count"]
                after = reorder(before, c, w)
                if not w:
                    assert set(after) == set(before)
                hits.update({k: n for k in after})
                avail.update({k: n for k in c})
                replaced += n * len(set(after) - set(before))
            out[str(w)] = dict(replaced=replaced, hits=dict(hits))
        by_run[k] = dict(plans=sum(seen.values()), candidates=dict(avail), variants=out)
    return by_run


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "export":
        export(sys.argv[2], Path("results/candidate_groups.json"))
    else:
        root = (
            Path(sys.argv[1])
            if len(sys.argv) > 1
            else Path(__file__).resolve().parents[1]
        )
        print(json.dumps(audit(root), indent=2, sort_keys=True))
