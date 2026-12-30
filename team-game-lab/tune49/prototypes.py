"""Nonparametric memory of approved visual training regions. No cursor or position keys."""

import numpy as np
import json
import cv2
import mlx.core as mx


def features(rgb, attr):
    pixels = np.stack(
        [cv2.resize(t, (10, 10), interpolation=cv2.INTER_AREA).reshape(-1) for t in rgb]
    )
    return np.column_stack((attr * 2.0, pixels / 255.0)).astype("f")


def fit():
    from records49 import read, T

    rows = read(T / "manifest.jsonl")
    meta = json.loads((T / "v4/model.json").read_text())
    X = []
    Y = []
    for path in sorted((T / "tiles").glob("*.npz")):
        r = rows[int(path.stem.split("-")[0])]
        if r["split"] != "fit":
            continue
        with np.load(path) as a:
            if len(a["ids"]) == 0:
                continue
            X.append(features(a["rgb"][a["ids"]], a["attr"][a["ids"]]))
            Y.extend(meta["labels"].index(n) for n in a["names"])
    x, y = np.concatenate(X), np.array(Y)
    order = np.argsort(y)
    assert len(np.unique(y)) == len(meta["labels"])
    np.savez(T / "prototypes.npz", x=x[order], y=y[order])


class Prototype:
    def __init__(self, path):
        data = np.load(str(path))
        self.x = data["x"]
        self.ind = np.unique(data["y"], return_index=True)[1]
        self.a = (self.x**2).sum(1)[None]

    def distance(self, rgb, attr):
        x = features(rgb, attr)
        d = np.maximum(self.a + (x**2).sum(1)[:, None] - 2.0 * x @ self.x.T, 0.0)
        return np.sqrt(np.minimum.reduceat(d, self.ind, axis=1))


def fused(net, meta, forest, xyz, rgb, attr, strength=3.0):
    distance = forest.distance(rgb, attr)
    raw = np.asarray(net(mx.array(rgb), mx.array(attr)))
    scores = raw - strength * (distance - 2.0)
    scores = np.vstack([np.asarray(net.null)[None], scores])
    return {
        name: None if i == 0 else xyz[i - 1].tolist()
        for name, i in zip(meta["labels"], scores.argmax(0))
    }


if __name__ == "__main__":
    fit()
