"""Fine tune the existing Lumine2 localization head on recorded cross-game actions."""

import sys
import time
from pathlib import Path
from collections import Counter

import mlx.core as mx
import mlx.nn as nn
import numpy as np
from mlx.optimizers import AdamW

ROOT = Path(__file__).resolve().parent
LAB = ROOT.parent / "link29"
if not LAB.exists():
    LAB = ROOT.parent / "visual_actions"
sys.path.insert(0, str(LAB))
CWD = Path.cwd()
from fit_link import load
from link_model import Link, GH, GW, decode, guard


def objective(net, rgb, z, classes, target, offsets, mask):
    scores, delta = net(rgb, z)
    rows = mx.arange(len(z))[:, None]
    logits = scores.transpose(0, 2, 1)[rows, classes]
    # The existing training protocol includes one no-target class.
    logits = mx.pad(logits, [(0, 0), (0, 0), (0, 1)], constant_values=7.0)
    chosen = mx.take_along_axis(logits, target[..., None], axis=-1)[..., 0]
    ce = mx.logsumexp(logits, axis=-1) - chosen
    active = target < GH * GW
    dist = mx.sum(
        (delta[rows, mx.minimum(target, GH * GW - 1)] - offsets) ** 2, axis=-1
    )
    # Penalize empty responses on demonstrated actions, retain genuine no-target examples.
    miss = mx.logaddexp(mx.zeros_like(chosen), logits[..., -1] - chosen)
    cost = ce + mx.where(active, 3.0 * dist + 0.35 * miss, 0.8 * ce)
    return mx.sum(cost * mask) / mx.sum(mask)


def evaluate(net, data, meta):
    totals = Counter()
    by_game = Counter()
    errors = []
    for start in range(0, len(meta), 12):
        im, z, c, _, _, mask = [a[start : start + 12] for a in data]
        s, d = net(im, z)
        s, d = np.asarray(s), np.asarray(d)
        for k, (g, negative, points, w, h) in enumerate(meta[start : start + 12]):
            channels = c[k].tolist()[: int(mask[k].sum().item())]
            pred = decode(s[k], d[k], channels, w, h)
            wait = any(t < 7 for x, y, t in pred)
            if negative:
                totals["wait" if wait else "false"] += 1
                continue
            tol = {"florr": 12, "chess": 34, "star": 17, "mine": 31, "dock": 22}.get(
                g, 23
            )
            worst = max(
                float(np.hypot(x - u, y - v)) for (x, y, _), (u, v) in zip(pred, points)
            )
            key = "idle" if wait else "correct" if worst < tol else "wrong"
            totals[key] += 1
            by_game[g] += int(key == "correct")
            errors.append(worst)
    score = (
        totals["correct"] - totals["wrong"] - 2 * totals["false"] - 0.5 * totals["idle"]
    )
    print(
        dict(totals), dict(by_game), "median", round(np.median(errors), 2), flush=True
    )
    return score, -float(np.median(errors))


def train(initial, output, epochs=12, *, offset_only=False):
    guard(True)
    mx.set_cache_limit(256 * 2**20)
    mx.random.seed(410)
    train, valid, meta = load()
    model = Link()
    model.load_weights(str(initial))
    if offset_only:
        model.freeze()
        model.project.unfreeze()
    opt = AdamW(
        0.002 if offset_only else 0.00027, weight_decay=0 if offset_only else 0.01
    )
    step = nn.value_and_grad(model, objective)
    best = evaluate(model, valid, meta)
    model.save_weights(str(output))
    for epoch in range(epochs):
        guard()
        start = time.monotonic()
        if epoch == epochs // 2:
            opt.learning_rate = 0.0005 if offset_only else 0.00008
        perm = mx.random.permutation(len(train[0]))
        for i in range(0, len(perm), 12):
            if i % 240 == 0:
                guard()
            value, grad = step(model, *(arr[perm[i : i + 12]] for arr in train))
            if offset_only:
                # The last two channels regress subcell offsets. Preserve every action logit.
                for g in grad["project"].values():
                    g[:-2] = 0
            opt.update(model, grad)
            mx.eval(model.parameters(), opt.state, value)
        print(
            epoch + 1,
            round(time.monotonic() - start, 2),
            round(mx.get_peak_memory() / 2**30, 3),
            end=" ",
        )
        score = evaluate(model, valid, meta)
        if score > best:
            model.save_weights(str(output))
            best = score
            print("selected", epoch + 1, flush=True)


if __name__ == "__main__":
    train(
        *((CWD / arg).resolve() for arg in sys.argv[1:3]),
        offset_only="--offset" in sys.argv,
    )
