"""Model card appearance variation under partial occlusion during training."""

import numpy as np
from match50 import features
from learn50 import logistic


def fit(ref, classes, extra):
    rng = np.random.default_rng(5151)
    data = [ref]
    gold = [classes]
    for rgb, names, live in extra:
        if live:
            m = names != ""
            data.append(rgb[m])
            gold.append(names[m])
    data = np.concatenate(data)
    gold = np.concatenate(gold)
    xs = []
    ys = []
    for j in range(8):
        batch = rng.choice(len(data), size=200)
        crops = data[batch].copy()
        for crop in crops:
            a, b = rng.integers(3, 10, 2)
            region = crop[
                :: -1 if rng.random() < 0.5 else 1, :: -1 if rng.random() < 0.5 else 1
            ]
            region[:a, :b] = np.median(region[:4], axis=(0, 1))
        z = features(crops, ref)
        same = gold[batch, None] == classes[None]
        pos = z[same]
        neg = z[~same]
        hard = neg[np.argsort(neg[:, 2])[: len(pos) * 4]]
        xs.extend((pos, hard))
        ys.extend((np.ones(len(pos), bool), np.zeros(len(hard), bool)))
    return logistic(np.vstack(xs), np.concatenate(ys), 1)


def monotone(z, y, wp):
    """Fit a nonincreasing score in each appearance distance."""
    scale = z.std(axis=0) + 1e-6
    x = np.column_stack((z / scale, np.ones(len(y))))
    w = np.where(y, wp, 1.0)
    coeff = np.zeros(x.shape[1])
    for step in range(55):
        for j in range(len(coeff)):
            p = 1 / (1 + np.exp(-np.clip(x @ coeff, -32, 32)))
            g = (w * (p - y)) @ x[:, j] + coeff[j]
            h = (w * p * (1 - p)) @ (x[:, j] ** 2) + 1
            coeff[j] -= np.clip(g / h, -3, 3)
            if j < len(scale):
                coeff[j] = min(coeff[j], 0)
    return np.r_[coeff[:-1] / scale, coeff[-1]]
