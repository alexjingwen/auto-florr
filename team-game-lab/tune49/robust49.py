"""Fresh inference on real canvas rasters. Compare grouping sensitivity per frame."""

from collections import Counter, defaultdict
from pathlib import Path
import cv2
import numpy as np
from records49 import read, T
from score49 import save
from policy49 import load_model, describe, encode
from geometry49 import Prior, fused, ensemble
from vision49 import regions
from run44 import model, V


def main():
    m = model()
    net, _, meta = load_model(T / "v4", 4)
    prior = Prior(T / "layout.npz")
    scores = defaultdict(Counter)
    truth = {
        Path(r["path"]).name: r
        for r in read(T / "manifest.jsonl")
        if r["split"] == "test"
    }
    trials = read(T / "stress/events.jsonl")
    assert len(trials) == 64
    for extra in [False, True]:
        cases = (
            trials if extra else [dict(file=f, scale=1, offset=[0, 0]) for f in truth]
        )
        for j, s in enumerate(cases):
            if j % 10 == 0:
                V.guard()
            r = truth[s["file"]]
            scale = s["scale"]
            im = cv2.imread(str(T / "stress" / f"{s['i']}.png") if extra else r["path"])
            cache = T / "stress" / (str(s.get("i")) + ".npy")
            if extra and not cache.exists():
                np.save(cache, encode(m.vision, im))
            heat = (
                np.load(cache) if extra else np.load(T / "cache" / (r["sha"] + ".npy"))
            )
            boxes = regions(im)
            a = describe(im, heat, 0.16, boxes)
            b = describe(im, heat, 0.30, boxes)
            for tol in [0.16, 0.30, "combined"]:
                if tol == "combined":
                    points = ensemble(net, meta, prior, a, b[2])
                else:
                    points = fused(net, meta, prior, *(a if tol == 0.16 else b), 72.0)
                good = {
                    n: points.get(n) is not None
                    and np.max(
                        np.abs(
                            np.array(points[n]) - np.array([x, y]) * scale - s["offset"]
                        )
                    )
                    < size * scale
                    for n, x, y, size in r["labels"]
                }
                sc = scores[
                    "canvas" if extra else "original", str(tol), r["game"], scale
                ]
                sc["frames"] += 1
                sc["both"] += int(sum(good[a] and good[b] for a, b in r["examples"]))
                sc["pairs"] += len(r["examples"])
                sc["picked"] += int(all(good[x] for x in s["pair"])) if extra else 0
                sc["slots"] += int(
                    sum(v for k, v in good.items() if k.startswith("主栏"))
                )
                sc["labels"] += int(sum(good.values()))
                sc["total"] += len(good)
    save(
        T / "results/robust.csv",
        [
            dict(batch=b, tolerance=t, game=g, scale=s, **c)
            for (b, t, g, s), c in sorted(scores.items())
        ],
    )


if __name__ == "__main__":
    main()
