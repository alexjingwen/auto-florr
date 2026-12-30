from records49 import read, T
import numpy as np
from policy49 import load_model
from prototypes import fused, Prototype
from collections import Counter
import csv


def evaluate():
    forest = Prototype(T / "prototypes.npz")
    models = [(e, *load_model(T / "v4", e)) for e in [4, 8, 16]]
    out = []
    for e, net, gate, meta in models:
        for weight in [0, 1.5, 3, 6, 12]:
            score = Counter()
            for i, r in enumerate(read(T / "manifest.jsonl")):
                if r["split"] != "test":
                    continue
                with np.load(T / "tiles" / f"{i}-0.npz") as data:
                    pred = fused(
                        net, meta, forest, data["xy"], data["rgb"], data["attr"], weight
                    )
                hits = {
                    name: pred.get(name) is not None
                    and np.max(np.abs(np.array(pred[name]) - [x, y])) < size
                    for name, x, y, size in r["labels"]
                }
                if r["game"] == "inventory":
                    score["slot"] += int(
                        sum(q for k, q in hits.items() if k.startswith("主栏"))
                    )
                    score["source"] += int(
                        sum(q for k, q in hits.items() if not k.startswith("主栏"))
                    )
                    score["known"] += sum(
                        a in meta["labels"] and b in meta["labels"]
                        for a, b in r["examples"]
                    )
                if r["game"] == "hud":
                    score["talents"] += int(hits["天赋"])
                score[r["game"]] += int(
                    sum(hits[a] and hits[b] for a, b in r["examples"])
                )
            row = dict(epoch=e, weight=weight, **score)
            out.append(row)
            print(row, flush=True)
    with (T / "results/calibration.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=out[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(out)


if __name__ == "__main__":
    evaluate()
