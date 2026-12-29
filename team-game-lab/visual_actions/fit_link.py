import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from time import monotonic

import cv2
import numpy as np
from mlx.optimizers import AdamW

from link_model import (
    GH,
    GW,
    Link,
    cache_name,
    decode,
    guard,
    loss,
    mx,
    nn,
    pixels,
    queries,
    read,
    task,
)


def dataset():
    fl = json.loads(Path("florr.json").read_text())
    rows = fl + read("train") + read("blank") + read("chess_full")
    used = set()
    chess = read("chess_full")
    if len(chess) != 440 or {r["i"] for r in chess} != set(range(440)):
        raise RuntimeError("Expected every training and validation puzzle exactly once")
    if len(read("train")) != 400 or len(read("blank")) != 28:
        raise RuntimeError("Complete both game collection batches before training")
    count = Counter()
    groups = Counter()
    for r in rows:
        if not (r["hit"] or r.get("negative")):
            continue
        game = r["game"]
        im = cv2.imread(r["file"])
        digest = hashlib.sha256(im.tobytes()).hexdigest()
        if digest in used:
            continue
        used.add(digest)
        if game == "chess":
            valid = r["i"] >= 380
            assert r["i"] < 440
        elif game == "florr":
            valid = r["stamp"] >= fl[max(0, len(fl) - 24)]["stamp"]
        else:
            valid = (
                (int(r["key"].rsplit("-", 1)[1]) % 7 == 6)
                if game != "mine"
                else r["episode"] % 5 == 4
            )
        d = mx.load(str(cache_name(r)))
        x, y, conf = d["p"].tolist()
        h, w = im.shape[:2]
        if game != "florr" and np.hypot(x - r["x"], y - r["y"]) > 6:
            count["unreliable_cursor"] += 1
            continue
        if not np.isfinite(x + y) or not (0 <= x < w and 0 <= y < h):
            continue
        negative = r.get("negative", False)
        cmd = r["cmd"]
        if not negative:
            x += cmd["dx"]
            y += cmd["dy"]
        points = [(x, y)]
        if cmd.get("drag"):
            points.append((x + cmd["drag"][0], y + cmd["drag"][1]))
        if any(not (0 <= a < w and 0 <= b < h) for a, b in points):
            continue
        channels = queries(task(r))
        idx = []
        offset = []
        for j in range(len(channels)):
            if negative:
                idx.append(GW * GH)
                offset.append([0.0, 0.0])
                continue
            u, v = points[j]
            u = u * GW / w
            v = v * GH / h
            idx.append(int(v) * GW + int(u))
            offset.append([u - int(u) - 0.5, v - int(v) - 0.5])
        mask = [1.0, float(len(channels) == 2)]
        if len(channels) == 1:
            channels.append(0)
            idx.append(0)
            offset.append([0.0, 0.0])
        split = "val" if valid else "train"
        groups[game, split] += 1
        count[split, "negative" if negative else "positive"] += 1
        yield (
            split,
            (game, r.get("negative", False), points, w, h),
            [
                mx.array(pixels(im)),
                d["z"],
                mx.array(channels),
                mx.array(idx),
                mx.array(offset),
                mx.array(mask),
            ],
        )
    print("rows", groups, count, flush=True)


def load():
    groups = {"train": [], "val": []}
    meta = []
    for i, (split, info, row) in enumerate(dataset()):
        if i % 64 == 0:
            guard()
        if split == "val":
            meta.append(info)
        groups[split].append(row)
    data = []
    for split in ["train", "val"]:
        arrays = []
        for field in zip(*groups[split]):
            a = mx.stack(field)
            mx.eval(a)
            arrays.append(a)
        data.append(arrays)
        groups[split].clear()
    return *data, meta


def evaluate(model, valid, meta, ablate=False):
    totals = Counter()
    hits = Counter()
    for start in range(0, len(meta), 12):
        im, z, c, _, _, mask = [a[start : start + 12] for a in valid]
        if ablate:
            z = mx.zeros_like(z)
        s, d = model(im, z)
        s = np.asarray(s)
        d = np.asarray(d)
        for k, (g, negative, points, w, h) in enumerate(meta[start : start + 12]):
            tag = "absent" if negative else g
            totals[tag] += 1
            q = c[k].tolist()[: int(mask[k].sum().item())]
            pred = decode(s[k], d[k], q, w, h)
            if negative:
                good = any(a[2] < 7 for a in pred)
            else:
                tol = {
                    "florr": 12,
                    "chess": 34,
                    "star": 17,
                    "mine": 31,
                    "dock": 22,
                }.get(g, 23)
                good = all(
                    t >= 7 and np.hypot(x - a, y - b) < tol
                    for (x, y, t), (a, b) in zip(pred, points)
                )
            hits[tag] += int(good)
    return {k: [hits[k], v] for k, v in totals.items()}


def fit(epochs):
    guard(True)
    mx.random.seed(29)
    train, valid, meta = load()
    model = Link()
    opt = AdamW(0.002, weight_decay=0.01)
    fn = nn.value_and_grad(model, loss)
    best = -1
    print("initial", evaluate(model, valid, meta), flush=True)
    for epoch in range(epochs):
        guard()
        t = monotonic()
        nums = mx.random.permutation(len(train[0]))
        if epoch == int(0.65 * epochs):
            opt.learning_rate = 0.00055
        costs = []
        for i in range(0, len(nums), 12):
            if i % 240 == 0:
                guard()
            batch = [a[nums[i : i + 12]] for a in train]
            value, g = fn(model, *batch)
            opt.update(model, g)
            mx.eval(model.parameters(), opt.state, value)
            costs.append(value.item())
        stats = evaluate(model, valid, meta)
        score = (
            sum(h / n for h, n in stats.values()) / len(stats)
            + stats["chess"][0] / stats["chess"][1]
        )
        print(
            epoch + 1,
            round(np.mean(costs), 4),
            stats,
            round(score, 4),
            round(mx.get_peak_memory() / 2**30, 3),
            round(monotonic() - t, 2),
            flush=True,
        )
        if score > best:
            model.save_weights("link.safetensors")
            best = score
    model.load_weights("link.safetensors")
    print("best", evaluate(model, valid, meta))
    print("without_visual_tokens", evaluate(model, valid, meta, True))


if __name__ == "__main__":
    fit(int(sys.argv[1]) if len(sys.argv) > 1 else 32)
