"""Audit retrieved cards per Qwen plan, distinct from citations or effects."""

from pathlib import Path
import csv, json, collections, sys


def count(root):
    out = {}
    cards = json.loads((root / "results/cards.json").read_text())
    for k, sub in zip("ABCD", ["results", "effects", "recovery", "context"]):
        p = root / sub
        if not (p / "nodes.csv").exists():
            continue
        rows = list(csv.DictReader((p / "steps.csv").open()))
        nodes = list(csv.DictReader((p / "nodes.csv").open()))
        plans = [s for s in rows if s["planned"] == "1"]
        assert [s["step"] for s in plans] == [s["step"] for s in nodes]
        assert all(r["knowledge"] == "46" for r in plans)
        sets = [r["node_ids"].split() for r in nodes]
        assert all(len(group) == len(set(group)) <= 9 for group in sets)
        counts = collections.Counter(s for g in sets for s in g)
        gear = {
            str(c["id"]): dict(count=counts["n" + str(c["id"]) + ".0"], fact=c["fact"])
            for c in cards
        }
        out[k] = dict(
            plans=len(plans),
            card_hits=gear,
            all_nodes=dict(counts),
            unique_sets=len({tuple(sorted(g)) for g in sets}),
        )
    return out


if __name__ == "__main__":
    root = (
        Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
    )
    print(json.dumps(count(root), sort_keys=True, ensure_ascii=False, indent=2))
