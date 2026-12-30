"""Estimate visibility from competition between regions using only fully labeled training images."""

from pathlib import Path
import numpy as np
from policy49 import load_model, mx
from geometry49 import Prior, combined_scores
from records49 import read, T
from score49 import save


def features(net, prior, rgb, attr, alt=None):
    logits = (
        combined_scores(net, prior, rgb, attr, alt)
        if alt is not None
        else np.asarray(net(mx.array(rgb), mx.array(attr))) + 72 * prior.extra(attr)
    )
    scores = logits - np.asarray(net.null)[None]
    idx = scores.argmax(0)
    top = scores.max(0)
    second = np.partition(scores, -2, axis=0)[-2]
    strength = top - scores.max(1)[idx]
    return np.stack([top, top - second, strength], 1), idx


def train(x, y, weight):
    mean = x.mean(0)
    std = np.maximum(x.std(0), 0.001)
    z = np.column_stack(((x - mean) / std, np.ones(len(x))))
    coef = np.zeros(z.shape[1])
    w = np.where(y, weight, 1.0)
    for _ in range(32):
        p = 1 / (1 + np.exp(-np.clip(z @ coef, -36, 36)))
        g = z.T @ (w * (p - y)) + coef
        h = z.T @ ((w * p * (1 - p))[:, None] * z) + np.eye(z.shape[1])
        coef -= np.linalg.solve(h, g)
    return np.r_[coef[:-1] / std, coef[-1] - mean @ (coef[:-1] / std)]


def main():
    data = read(T / "manifest.jsonl")
    chosen = [
        i
        for i, r in enumerate(data)
        if r["kind"] == "annotation" and r["split"] == "fit"
    ]
    net, gate, meta = load_model(T / "v6", 4)
    seen = [{n for n, *_ in data[i]["labels"]} for i in chosen]
    # Only use terms with both positive and negative evidence in exhaustive annotations.
    names = sorted(set.union(*seen) - set.intersection(*seen))
    ids = np.array([meta["labels"].index(a) for a in names])
    prior = Prior(T / "layout.npz")
    x = []
    y = []
    for i, shown in zip(chosen, seen):
        for p in sorted((T / "tiles").glob(f"{i}-*.npz")):
            with np.load(p) as a:
                f, _ = features(net, prior, a["rgb"], a["attr"])
            x.extend(f[ids])
            y.extend([k in shown for k in names])
    x = np.array(x)
    y = np.array(y, dtype=int)
    cfg = {str(w): train(x, y, w) for w in [1, 1.25, 1.5, 1.75, 2, 3, 10, 30]}
    np.savez(T / "presence.npz", ids=ids, **cfg)
    out = []
    for w in ["original", *cfg]:
        for batch in ["original", "scaled"]:
            counts = dict(
                trials=0,
                absent=0,
                moved=0,
                present=0,
                found=0,
                correct=0,
                requested=0,
                requested_hit=0,
            )
            items = []
            if batch == "original":
                pairs = {
                    r["file"]: r["pair"]
                    for r in read(T / "plans.jsonl")
                    if r["kind"] == "inventory"
                }
                for i, r in enumerate(data):
                    if r["split"] == "test" and r["kind"] == "annotation":
                        with np.load(T / "visible" / f"orig-{i}.npz") as a:
                            items.append(
                                (
                                    r,
                                    pairs[Path(r["path"]).name],
                                    1,
                                    [0, 0],
                                    a["xy"],
                                    a["rgb"],
                                    a["attr"],
                                    a["alt"],
                                )
                            )
            else:
                for r in read(T / "stress/events.jsonl"):
                    if r["pair"][0] == r["pair"][1]:
                        continue
                    target = next(
                        q
                        for q in data
                        if Path(q["path"]).name == r["file"] and q["split"] == "test"
                    )
                    with np.load(T / "visible" / f"{r['i']}.npz") as a:
                        items.append(
                            (
                                target,
                                r["pair"],
                                r["scale"],
                                r["offset"],
                                a["xy"],
                                a["rgb"],
                                a["attr"],
                                a["alt"],
                            )
                        )
            for r, pair, scale, offset, xy, rgb, attr, alt in items:
                loc = {n: ([px, py], d) for n, px, py, d in r["labels"]}
                f, idx = features(net, prior, rgb, attr, alt)
                keep = f[:, 0] > 0
                if w != "original":
                    keep &= f @ cfg[w][:3] + cfg[w][3] > 0
                for n, j in zip(names, ids):
                    counts["trials"] += 1
                    if n not in loc:
                        counts["absent"] += 1
                        counts["moved"] += int(keep[j])
                    else:
                        counts["present"] += 1
                        counts["found"] += int(keep[j])
                        p, d = loc[n]
                        ok = int(
                            keep[j]
                            and np.max(
                                np.abs(xy[idx[j]] - np.array(p) * scale - offset)
                            )
                            < d * scale
                        )
                        counts["correct"] += ok
                        if n == pair[0]:
                            counts["requested"] += 1
                            counts["requested_hit"] += ok
            out.append(dict(batch=batch, weight=w, **counts))
    save(T / "results/presence.csv", out)


def prepare():
    from vision49 import describe, regions
    import cv2

    (T / "visible").mkdir(exist_ok=True)

    def record(name, im, p):
        boxes = regions(im)
        xy, rgb, attr = describe(im, p, 0.16, boxes)
        alt = describe(im, p, 0.30, boxes)[2]
        np.savez(T / "visible" / f"{name}.npz", xy=xy, rgb=rgb, attr=attr, alt=alt)

    for i, r in enumerate(read(T / "manifest.jsonl")):
        if r["kind"] == "annotation" and r["split"] == "test":
            record(
                f"orig-{i}",
                cv2.imread(r["path"]),
                np.load(T / "cache" / (r["sha"] + ".npy")),
            )
    for r in read(T / "stress/events.jsonl"):
        if r["pair"][0] == r["pair"][1]:
            continue
        i = r["i"]
        im = cv2.imread(str(T / "stress" / f"{i}.png"))
        record(i, im, np.load(T / "stress" / f"{i}.npy"))


if __name__ == "__main__":
    prepare()
    main()
