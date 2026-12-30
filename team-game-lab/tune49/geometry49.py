"""Estimate per-token layout likelihoods from region relations, not screen positions."""

import numpy as np
import json
import mlx.core as mx


def codes(attr):
    g = attr[:, -23:]
    ranks = np.rint(g[:, 3:5] * 5).astype("i")
    return ranks[:, 0] * 11 + ranks[:, 1]


def fit():
    from records49 import read, T

    rows = read(T / "manifest.jsonl")
    meta = json.loads((T / "v4/model.json").read_text())
    hist = np.zeros((len(meta["labels"]), 121))
    stats = []
    support = [set() for _ in hist]
    for p in sorted((T / "tiles").glob("*.npz")):
        r = rows[int(p.stem.split("-")[0])]
        if r["split"] != "fit":
            continue
        with np.load(p) as a:
            z = codes(a["attr"])
            for n, i in zip(a["names"], a["ids"]):
                j = meta["labels"].index(n)
                hist[j, z[i]] += 1
                support[j].add(r["sha"])
                stats.append((j, z[i], a["attr"][i, -23]))
    hist /= np.maximum(1, hist.sum(1, keepdims=True))
    center = []
    spread = []
    for j in range(len(hist)):
        samples = [s for k, q, s in stats if k == j and q == hist[j].argmax()]
        center.append(np.mean(samples))
        spread.append(np.std(samples))
    np.savez(
        T / "layout.npz",
        p=hist,
        center=center,
        spread=spread,
        support=[len(q) for q in support],
    )


class Prior:
    def __init__(self, path):
        with np.load(path) as a:
            self.prob = a["p"]
            self.support = a["support"]
            self.center = a["center"]
            self.spread = a["spread"]

    def extra(self, attr):
        # A detached or isolated component does not imply a particular ordinal.
        p = self.prob.copy()
        p[:, 0] = 0
        z = codes(attr)
        likelihood = p[:, z].T
        size = np.abs(attr[:, -23:-22] - self.center[None]) / (
            self.spread[None] + 0.025
        )
        return (
            (likelihood * np.exp(-0.5 * size**2) - 0.35 * p.max(1)[None])
            * p.max(1)[None] ** 2
            * (self.support / (6 + self.support))[None] ** 2
        )


def fused(net, meta, forest, xyz, rgb, attr, strength=24.0):
    raw = np.asarray(net(mx.array(rgb), mx.array(attr)))
    scores = raw + strength * forest.extra(attr)
    scores = np.vstack([np.asarray(net.null)[None], scores])
    return {
        name: None if i == 0 else xyz[i - 1].tolist()
        for name, i in zip(meta["labels"], scores.argmax(0))
    }


if __name__ == "__main__":
    fit()


def combined_scores(net, prior, rgb, attr, alt, strength=72.0):
    # For each term, prefer the grouping with stronger learned layout evidence.
    # Pixel recognition and the relational features must use the same grouping.
    strict = prior.extra(attr)
    loose = prior.extra(alt)
    modes = prior.prob.argmax(1)
    scores = np.asarray(net(mx.array(rgb), mx.array(attr))) + strength * strict
    conflict = (modes != 0) & (codes(attr)[scores.argmax(0)] != modes)
    if conflict.any():
        fallback = np.asarray(net(mx.array(rgb), mx.array(alt))) + strength * loose
        use_loose = (
            conflict
            & (codes(alt)[fallback.argmax(0)] == modes)
            & (prior.prob.max(1) > 0.5)
        )
        scores[:, use_loose] = fallback[:, use_loose]
    return scores


def ensemble(net, meta, prior, feat, alt, strength=72.0):
    xyz, rgb, attr = feat
    scores = combined_scores(net, prior, rgb, attr, alt, strength)
    scores = np.vstack([np.asarray(net.null)[None], scores])
    return {
        name: None if i == 0 else xyz[i - 1].tolist()
        for name, i in zip(meta["labels"], scores.argmax(0))
    }
