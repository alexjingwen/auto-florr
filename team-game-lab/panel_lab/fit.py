"""Fit an independent extended button reader; keep complete layouts out of optimization."""

import argparse, collections, hashlib, json, resource, time
import cv2, numpy as np
from env30 import guard, mx, here
import mlx.nn as nn
from mlx.optimizers import AdamW
from word_actor import PANEL_WORDS as WORDS, Reader, classify, decode

legacy = here.parent / "link31"
if not legacy.exists():
    legacy = here.parent / "word_lab"
OLD_TRAIN = {3301, 3302, 3303, 4011, 4012, 4013, 9101, 9102, 9103, 9501, 9502, 9503}
OLD_VALID = {3501, 3502, 3503, 4401, 4402, 4403, 9301, 9302, 9303, 9601, 9602, 9603}
NEW_TRAIN = {
    32001,
    32002,
    32003,
    32101,
    32102,
    32103,
    32301,
    32302,
    32303,
    32501,
    32502,
    32503,
}
NEW_VALID = {32201, 32401, 32601}


def fingerprint(t):
    return hashlib.sha256(t).digest()


def family(t):
    # A coarse mask groups the same rendered letters across small colour shifts.
    mask = cv2.resize(t[:, :, 0], (24, 12), interpolation=cv2.INTER_AREA)
    return np.packbits(mask > 120).tobytes()


def cached(path, allowed):
    with np.load(path, allow_pickle=False) as z:
        tiles = z["tiles"]
        coords = z["coords"]
        for seed, key, q, points, i, j, digest in json.loads(str(z["records"])):
            if seed in allowed:
                yield key, q, points, tiles[i:j], coords[i:j], digest


def sources(train, batches):
    for name in ("oldtrain", "oldvariety", "train", "more"):
        yield from cached(legacy / (name + ".npz"), OLD_TRAIN if train else OLD_VALID)
    if train:
        for index in range(1, batches + 1):
            yield from cached(here / f"batch{index}.npz", NEW_TRAIN)
    else:
        yield from cached(here / "validation.npz", NEW_VALID)
        if batches >= 3:
            yield from cached(here / "calibration.npz", NEW_VALID)
        if batches == 4:
            yield from cached(here / "challenge.npz", NEW_VALID)


def annotation(tile, coord, q, points):
    x, y, h = coord
    target = np.zeros(len(WORDS), np.float32)
    known = target.copy()
    known[WORDS.index(q)] = 1.0
    if "飞船" in points:
        known[-1] = 1.0
    offset = np.zeros(2, np.float32)
    ink = tile[:, :, 0] > 120
    if ink[:, 10:30].mean() > 0.75 and np.count_nonzero(ink[:, :-1] != ink[:, 1:]) < 90:
        known[:] = 1.0
    else:
        for word, (u, v) in points.items():
            if abs(x - u) < 8 and abs(y - v) < 8:
                target[WORDS.index(word)] = 1.0
                known[:] = 1.0
                offset[:] = [(u - x) / h, (v - y) / h]
    return target, known, offset


def validation(batches):
    val = []
    boxes = []
    validation_shapes = set()
    digests = set()
    for key, q, points, tiles, coords, d in sources(False, batches):
        if d in digests:
            raise ValueError("duplicate validation frame")
        digests.add(d)
        val.append((key, q, points, len(boxes), len(boxes) + len(tiles), coords))
        boxes.extend(tiles)
        for t in tiles:
            validation_shapes.add(family(t))
    return val, boxes, validation_shapes, digests


def prepare(batches, naive=False, render=False):
    val, boxes, validation_shapes, digests = validation(batches)
    samples = {}
    blocked = set()
    groups = collections.Counter()
    for n, (key, q, points, tiles, coords, d) in enumerate(sources(True, batches)):
        if d in digests:
            raise ValueError("duplicate frame")
        digests.add(d)
        if n % 256 == 0:
            guard()
        groups["frames"] += 1
        groups["hits" if points else "no_target"] += 1
        # A surrounding panel can have nearly the same centre as the word.
        # Supervise only the innermost matching run for each confirmed endpoint.
        if points:
            ends = []
            for u, v in points.values():
                options = [
                    (p[2], abs(p[0] - u) + abs(p[1] - v), i)
                    for i, p in enumerate(coords)
                    if abs(p[0] - u) < 8
                    and abs(p[1] - v) < 8
                    and annotation(tiles[i], p, q, points)[0].any()
                ]
                if options:
                    ends.append(min(options)[-1])
            if len(ends) != len(points):
                groups["unmatched"] += 1
                continue
        for num, (t, c) in enumerate(zip(tiles, coords)):
            target, known, off = annotation(t, c, q, points)
            if target.any() and num not in ends:
                groups["outer"] += 1
                continue
            k = fingerprint(t)
            groups["raw_tiles"] += 1
            if target.any():
                groups["raw_positive"] += 1
            if not naive and family(t) in validation_shapes:
                groups["held_out"] += 1
                continue
            if naive:
                k = (k, len(samples))
            if k in blocked:
                continue
            if k in samples:
                groups["merged"] += 1
                _, other, mask, _ = samples[k]
                if np.any((other != target) & (mask > 0) & (known > 0)):
                    del samples[k]
                    blocked.add(k)
                else:
                    np.maximum(mask, known, out=mask)
                    np.maximum(other, target, out=other)
                continue
            samples[k] = (t, target, known, off)
    print("raw", groups, "conflicts", len(blocked))
    print(
        "browser positive",
        sum(int(x[1].any()) for x in samples.values()),
        "browser unique",
        len(samples),
    )
    if render:
        from render import training_tiles

        count = len(samples)
        for t, target, known, off in training_tiles(
            WORDS, wide=batches >= 3, varied=batches == 4
        ):
            if family(t) not in validation_shapes and fingerprint(t) not in blocked:
                samples.setdefault(fingerprint(t), (t, target, known, off))
        print("extra rendered", len(samples) - count)
    data = [np.stack(a) for a in zip(*samples.values())]
    totals = data[1].sum(axis=0).astype(int)
    print(
        "retained",
        len(samples),
        "pos",
        totals.sum(),
        "by_word",
        dict(zip(WORDS, totals.tolist())),
    )
    if np.min(totals) == 0:
        raise ValueError("missing class")
    if not naive:
        if any(fingerprint(t) in samples for t in boxes):
            raise ValueError("glyph leakage")
    return [mx.array(a) for a in data], (val, np.stack(boxes))


def measure(m, val, boxes):
    pred = [classify(m, boxes[i : i + 256]) for i in range(0, len(boxes), 256)]
    scores, offsets = [np.concatenate(a) for a in zip(*pred)]
    groups = {"old": collections.Counter(), "cabinet": collections.Counter()}
    for key, q, points, i, j, coords in val:
        labels = ["飞船", q] if key.startswith("dock-") else [q]
        pts = (
            decode(coords, scores[i:j], offsets[i:j], labels, WORDS)
            if 0 < j - i <= 192
            else {}
        )
        act = bool(pts) and all(pts[l][0] >= 0.995 for l in labels)
        ok = (
            act
            and points
            and all(
                abs(pts[l][1] - u) < 12 and abs(pts[l][2] - v) < 12
                for l, (u, v) in points.items()
            )
        )
        status = "hit" if ok else "wrong" if act else "miss" if points else "reject"
        groups["cabinet" if key.startswith("cabinet-") else "old"][status] += 1
    return groups


def selection_score(result):
    total = sum(result.values(), collections.Counter())
    return total["hit"] + total["reject"] - 3 * total["wrong"], -total["wrong"]


def subpixel(batch):
    """Random subpixel shifts in both axes; never wrap ink onto the opposite edge."""
    for axis in (1, 2):
        amt = mx.random.uniform(low=-0.52, high=0.52, shape=(len(batch), 1, 1, 1))
        if axis == 1:
            left = mx.concatenate((batch[:, 0:1], batch[:, :-1]), axis=1)
            right = mx.concatenate((batch[:, 1:], batch[:, -1:]), axis=1)
        else:
            left = mx.concatenate((batch[:, :, 0:1], batch[:, :, :-1]), axis=2)
            right = mx.concatenate((batch[:, :, 1:], batch[:, :, -1:]), axis=2)
        batch = (
            batch
            + mx.maximum(amt, 0) * (left - batch)
            + mx.maximum(-amt, 0) * (right - batch)
        )
    return batch


def fit(prefix, batches, naive, augment, seed, margin, render, resume, jitter):
    guard(True)
    mx.random.seed(seed)
    data, val = prepare(batches, naive, render)
    m = Reader(expanded=True)
    if resume:
        m.load_weights(resume)
    opt = AdamW(0.00019 if resume else 0.002, weight_decay=0.015)
    count = mx.sum(data[1], axis=0)
    weights = mx.clip(mx.sqrt(mx.mean(count) / count), 0.6, 2.0) if augment else 1.0

    def loss(model, x, y, mask, offset):
        score, d = model(x)
        score = score - margin * (2 * y - 1)
        ce = mx.logaddexp(score, 0.0) - y * score
        dist = mx.sum((d - offset) ** 2, axis=-1) * mx.sum(y, axis=-1)
        return mx.mean(mx.sum(ce * mask * (1 + 3 * y * weights), axis=-1) + 2.0 * dist)

    grad = nn.value_and_grad(m, loss)
    best = (-(10**9),) * 2
    best_epoch = 0
    for epoch in range(1, 49):
        guard()
        start = time.monotonic()
        if epoch in (12, 24, 36):
            opt.learning_rate = opt.learning_rate * 0.35
        order = mx.random.permutation(len(data[0]))
        losses = []
        for i in range(0, len(order), 128):
            idx = order[i : i + 128]
            batch = [a[idx] for a in data]
            if augment:
                gain = mx.random.uniform(low=0.82, high=1.16, shape=(len(idx), 1, 1, 2))
                batch[0] = mx.clip(
                    batch[0] * gain + mx.random.normal(batch[0].shape) * 5, 0, 255
                )
            if jitter:
                batch[0] = subpixel(batch[0].astype(mx.float32))
            value, g = grad(m, *batch)
            opt.update(m, g)
            mx.eval(m.parameters(), opt.state, value)
            losses.append(value.item())
        if epoch % 2:
            continue
        result = measure(m, *val)
        # Prefer missing a button over issuing a click to a different word.
        metric = selection_score(result)
        if metric > best:
            m.save_weights(prefix + ".safetensors")
            best_epoch = epoch
            best = metric
        print(
            epoch,
            round(float(np.mean(losses)), 6),
            {k: dict(v) for k, v in result.items()},
            "best",
            best_epoch,
            "MiB",
            round(mx.get_peak_memory() / 2**20),
            round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20),
            "s",
            round(time.monotonic() - start, 2),
            flush=True,
        )
        if epoch - best_epoch >= 10:
            break
    m.load_weights(prefix + ".safetensors")
    print("selected", best_epoch, measure(m, *val))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("prefix")
    p.add_argument("--batches", type=int, choices=(1, 2, 3, 4), default=4)
    p.add_argument("--resume")
    p.add_argument("--seed", type=int, default=320)
    p.add_argument("--naive", action="store_true")
    p.add_argument("--render", action="store_true")
    p.add_argument("--augment", action="store_true")
    p.add_argument("--jitter", action="store_true")
    p.add_argument("--margin", type=float, default=0.0)
    fit(**vars(p.parse_args()))
