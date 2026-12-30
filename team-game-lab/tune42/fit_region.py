"""Warm-start the existing local visual decoder. No game state is passed to the net."""

import json, sys, random
from pathlib import Path
from collections import Counter
import numpy as np
import cv2
import mlx.core as mx
import mlx.nn as nn
from mlx.optimizers import AdamW

LAB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(LAB), str(LAB / "reward_lab")]
from localize41 import Refiner, SIDE, patch
from compact_act_server import check_memory
from hit_reward import region_loss


def samples(records, folder, batch, limit):
    rows = [r for r in records if r["batch"] == batch and r["box"]]
    rng = random.Random(421)
    rng.shuffle(rows)
    count = Counter()
    for r in rows:
        if count[r["game"]] >= limit:
            continue
        count[r["game"]] += 1
        if sum(count.values()) % 50 == 0:
            check_memory()
        im = cv2.imread(str(folder / batch / (r["key"] + ".png")))
        if im is None:
            raise FileNotFoundError(r["key"])
        # Vary apparent scale and initial localization error, including valid edge clicks.
        l, t, h, v = r["box"]
        cx, cy = (l + h) / 2, (t + v) / 2
        for scale in (0.4, 0.65, 1.0):
            for _ in range(4):
                x = round(cx + rng.uniform(-36, 36) / scale)
                y = round(cy + rng.uniform(-36, 36) / scale)
                side = round(SIDE / scale)
                image = cv2.getRectSubPix(im, (side, side), (float(x), float(y)))
                if side != SIDE:
                    image = cv2.resize(
                        image, (SIDE, SIDE), interpolation=cv2.INTER_AREA
                    )
                bounds = np.array([l - x, t - y, h - x, v - y]) * SIDE / side
                yield (
                    image,
                    np.r_[np.ceil(bounds[:2]), np.floor(bounds[2:])].astype("f"),
                )
    print(batch, count, flush=True)


def dataset(records, folder, groups, n):
    pairs = [p for g in groups for p in samples(records, folder, g, n)]
    return [mx.array(np.stack(v)) for v in zip(*pairs)]


def assess(model, data):
    x, boxes = data
    preds = mx.concatenate([model(x[i : i + 96]) * SIDE for i in range(0, len(x), 96)])
    cost = region_loss(mx.round(preds), boxes)
    hits = int(mx.sum(cost == 0).item())
    print(
        "hits",
        hits,
        "of",
        len(x),
        "reward",
        round(1 - cost.mean().item(), 6),
        flush=True,
    )
    return hits, -cost.mean().item()


def replay(path):
    rng = random.Random(423)
    pairs = []
    for r in json.loads(Path(path).read_text()):
        image = cv2.imread(r["file"])
        if image is None:
            raise FileNotFoundError(r["file"])
        l, t, h, v = r["box"]
        # Balanced repetitions on smaller controls, with imperfect initial proposals.
        for _ in range(round(48 * 40 / (v - t + 1))):
            x = round((l + h) / 2 + rng.uniform(-24, 24))
            y = round((t + v) / 2 + rng.uniform(-23, 23))
            pairs.append(
                (patch(image, x, y), np.array([l - x, t - y, h - x, v - y], dtype="f"))
            )
    print("replay", len(pairs), flush=True)
    return [mx.array(np.stack(v)) for v in zip(*pairs)]


def train(folder, initial, *, mixed=True, retain=None):
    check_memory(loading=True)
    mx.set_cache_limit(120 * 2**20)
    mx.random.seed(420)
    records = list(map(json.loads, Path("labels.jsonl").read_text().splitlines()))
    groups = ["batch1", "batch2", "batch3"]
    if mixed:
        groups.append("calibration")
    x, b = dataset(records, folder, groups, 110)
    if retain:
        u, v = replay(retain)
        x, b = mx.concatenate([x, u]), mx.concatenate([b, v])
    val = dataset(records, folder, ["batch4"], 110)
    model = Refiner()
    model.load_weights(str(initial))
    best = assess(model, val)
    opt = AdamW(0.000025 if mixed else 0.00009, weight_decay=0)

    def loss(net, images, boxes):
        return region_loss(net(images) * SIDE, boxes).mean()

    step = nn.value_and_grad(model, loss)
    model.save_weights("region.safetensors")
    for epoch in range(12):
        check_memory()
        if epoch == 8:
            opt.learning_rate = 0.00002
        idx = mx.random.permutation(len(x))
        for i in range(0, len(x), 96):
            ids = idx[i : i + 96]
            cost, grad = step(model, x[ids], b[ids])
            opt.update(model, grad)
            mx.eval(model.parameters(), opt.state, cost)
        print(epoch + 1, round(mx.get_peak_memory() / 2**30, 3), end=" ")
        score = assess(model, val)
        if score > best:
            best = score
            model.save_weights("region.safetensors")
            print("selected", epoch + 1, flush=True)
    holdout = "validation" if mixed else "challenge"
    test = dataset(records, folder, [holdout], 378)
    for f in (initial, "region.safetensors"):
        model.load_weights(str(f))
        print(holdout, Path(f).name, end=" ")
        assess(model, test)


if __name__ == "__main__":
    train(
        *map(Path, sys.argv[1:3]),
        mixed="--original" not in sys.argv,
        retain=sys.argv[sys.argv.index("--retain") + 1]
        if "--retain" in sys.argv
        else None,
    )
