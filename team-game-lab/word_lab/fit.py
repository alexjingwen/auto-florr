"""Fit visual proposals. Only the image channels enter the model."""

import time, collections, resource, argparse
import numpy as np
from env30 import guard, mx
import mlx.nn as nn
from mlx.optimizers import AdamW
from samples import dataset, TRAIN
from word_actor import Reader, WORDS, classify, decode


def split(names):
    samples = []
    val = []
    boxes = []
    groups = collections.Counter()
    for seed, k, q, points, tiles, coords in dataset(names):
        groups[
            (
                "new" if seed > 9000 else "old",
                "train" if seed in TRAIN else "val",
                bool(points),
            )
        ] += 1
        if seed not in TRAIN:
            val.append((k, q, points, len(boxes), len(boxes) + len(tiles), coords))
            boxes.extend(tiles)
            continue
        for tile, (x, y, h) in zip(tiles, coords):
            target = np.zeros(len(WORDS), np.float32)
            known = target.copy()
            known[WORDS.index(q)] = 1
            if "飞船" in points:
                known[-1] = 1
            delta = np.zeros(2, np.float32)
            # A pale button surface and its lettering may both enclose a
            # demonstration. Do not assign word labels to flooded surfaces.
            ink = tile[:, :, 0] > 120
            if (
                ink[:, 10:30].mean() > 0.75
                and np.count_nonzero(ink[:, :-1] != ink[:, 1:]) < 90
            ):
                known[:] = 1
                samples.append((tile, target, known, delta))
                continue
            for name, (u, v) in points.items():
                if abs(x - u) < 8 and abs(y - v) < 8:
                    target[WORDS.index(name)] = 1
                    known[:] = 1
                    delta[:] = [(u - x) / h, (v - y) / h]
            samples.append((tile, target, known, delta))
    print("data", groups, flush=True)
    data = [mx.array(np.stack(a)) for a in zip(*samples)]
    print("tiles", len(samples), "class counts", mx.sum(data[1], axis=0).tolist())
    return data, (val, np.stack(boxes))


def loss(net, x, target, known, offset, margin=0.0):
    scores, d = net(x)
    scores = scores - margin * (2 * target - 1)
    ce = mx.logaddexp(scores, 0.0) - target * scores
    reg = mx.sum((d - offset) ** 2, axis=-1) * mx.sum(target, axis=-1)
    return mx.mean(mx.sum(ce * known * (1 + 3 * target), axis=-1) + 2.0 * reg)


def evaluate(net, val, boxes, verbose=False):
    preds = [classify(net, boxes[i : i + 256]) for i in range(0, len(boxes), 256)]
    probs, off = [np.concatenate(x, axis=0) for x in zip(*preds)]
    stats = collections.Counter()
    for k, q, target, i, j, coords in val:
        labels = ["飞船", q] if k.startswith("dock-") else [q]
        pts = decode(coords, probs[i:j], off[i:j], labels) if j > i else {}
        act = bool(pts) and all(pts[l][0] >= 0.995 for l in labels)
        ok = (
            act
            and target
            and all(
                abs(pts[l][1] - u) < 12 and abs(pts[l][2] - v) < 12
                for l, (u, v) in target.items()
            )
        )
        status = "hit" if ok else "wrong" if act else "miss" if target else "reject"
        stats[status] += 1
        if verbose and status in ["wrong", "miss"]:
            print(k, q, status, pts)
    return stats


def fit(prefix, names, seed=310, resume=None, margin=0.0):
    guard(True)
    mx.random.seed(seed)
    data, val = split(names)
    # Optional extra augmented sessions contribute training tiles only.
    if "zoomwide" in names:
        _, val = split([n for n in names if n != "zoomwide"])
    m = Reader()
    if resume:
        m.load_weights(resume)
    opt = AdamW(0.00015 if resume else 0.002, weight_decay=0.01)
    grad = nn.value_and_grad(m, lambda net, *args: loss(net, *args, margin=margin))
    best = (-1, -100000)
    best_epoch = 0
    for epoch in range(1, 65):
        guard()
        start = time.monotonic()
        if epoch in (14, 28, 44):
            opt.learning_rate = opt.learning_rate * 0.35
        order = mx.random.permutation(len(data[0]))
        losses = []
        for i in range(0, len(order), 128):
            idx = order[i : i + 128]
            batch = [a[idx] for a in data]
            if resume:
                # Fine-tune for contrast shifts and variable subpixel rendering.
                amp = mx.random.uniform(low=0.82, high=1.16, shape=(len(idx), 1, 1, 2))
                noise = mx.random.normal(batch[0].shape) * 5.0
                batch[0] = mx.clip(batch[0] * amp + noise, 0, 255)
            value, g = grad(m, *batch)
            opt.update(m, g)
            mx.eval(m.parameters(), opt.state, value)
            losses.append(value.item())
        if epoch % 2:
            continue
        stats = evaluate(m, *val)
        metric = (stats["hit"] + stats["reject"], -stats["wrong"])
        if metric > best:
            m.save_weights(prefix + ".safetensors")
            best = metric
            best_epoch = epoch
        print(
            epoch,
            round(float(np.mean(losses)), 6),
            dict(stats),
            "best",
            best_epoch,
            "peak MiB",
            round(mx.get_peak_memory() / 2**20),
            round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20),
            "s",
            round(time.monotonic() - start, 2),
        )
        if epoch - best_epoch >= 10:
            break
    m.load_weights(prefix + ".safetensors")
    print("selected", best_epoch, evaluate(m, *val, verbose=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("prefix")
    parser.add_argument("names", nargs="+")
    parser.add_argument("--resume")
    parser.add_argument("--seed", type=int, default=310)
    parser.add_argument("--margin", type=float, default=0.0)
    fit(**vars(parser.parse_args()))
