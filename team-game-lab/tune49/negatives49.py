"""Look for spurious predictions for unavailable items. No browser actions."""

from collections import Counter
import cv2
import numpy as np
from records49 import read, T
from score49 import save
from policy49 import load_model, describe, act
from geometry49 import ensemble, Prior
from vision49 import regions


def main():
    data = read(T / "manifest.jsonl")
    vocab = {
        n
        for r in data
        if r["game"] == "inventory" and r["split"] == "fit"
        for n, *_ in r["labels"]
        if not n.startswith("主栏")
    }
    net, gate, meta = load_model(T / "v6", 4)
    prior = Prior(T / "layout.npz")
    score = Counter()
    for r in data:
        if r["split"] != "test" or r["game"] != "inventory":
            continue
        im = cv2.imread(r["path"])
        p = np.load(T / "cache" / (r["sha"] + ".npy"))
        boxes = regions(im)
        pts = ensemble(
            net,
            meta,
            prior,
            describe(im, p, 0.16, boxes),
            describe(im, p, 0.30, boxes)[2],
        )
        for n in vocab - {x[0] for x in r["labels"]}:
            cmd = act(gate, meta, pts, [0, 0], n, "主栏第1格")
            score["missing_item"] += 1
            score["spurious_region"] += int(pts[n] is not None)
            score["unwanted_motion"] += int(
                bool(cmd["dx"] or cmd["dy"] or any(cmd["keys"]))
            )
    save(T / "results/negative.csv", [dict(score)])


if __name__ == "__main__":
    main()
