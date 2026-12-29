import json, random, collections, hashlib, time
import cv2, numpy as np
from env30 import guard, mx, here
import mlx.nn as nn
from mlx.optimizers import AdamW
from glyph_actor import Glyph, WORDS, image_features


def rows():
    seen = set()
    for folder in ("train", "variety"):
        for line in (here / folder / "scores.jsonl").read_text().splitlines():
            r = json.loads(line)
            if int(r["key"].split("-")[1]) not in (3301, 3302, 3303, 4011, 4012, 4013):
                continue
            f = here / folder / (r["key"] + ".png")
            digest = hashlib.sha256(f.read_bytes()).digest()
            if digest in seen:
                continue
            seen.add(digest)
            if not r["hit"] and not r["negative"]:
                continue
            points = []
            if r["hit"]:
                cmd = r["cmd"]
                x, y = r["x"] + cmd["dx"], r["y"] + cmd["dy"]
                if cmd["drag"]:
                    points.append(("飞船", x, y))
                    x += cmd["drag"][0]
                    y += cmd["drag"][1]
                points.append((r["goal"], x, y))
            yield f, points


def prepare():
    guard(True)
    rng = random.Random(301)
    inputs = []
    yclass = []
    offset = []

    def add(mask, x, y, label=0, dx=0.0, dy=0.0):
        x, y = round(x), round(y)
        crop = mask[y - 15 : y + 16, x - 23 : x + 24]
        if crop.shape != (31, 47):
            return
        inputs.append(crop.copy())
        yclass.append(label)
        offset.append((dx, dy))

    count = 0
    for f, points in rows():
        count += 1
        if count % 48 == 0:
            guard()
        im = cv2.imread(str(f))
        mask = image_features(im)
        for word, x, y0 in points:
            # Infer lettering size only for training augmentation via signal around
            # successful actions. No position or size is a network feature.
            area = mask[y0 - 24 : y0 + 25, x - 40 : x + 41]
            rows_used = np.where(np.max(area, axis=1) > 175)[0]
            if not len(rows_used):
                continue
            ht = rows_used[-1] - rows_used[0] + 1
            if ht < 10:
                continue
            for _ in range(6):
                scale = rng.uniform(13.5, 19.5) / ht
                reach = round(36 / scale)
                local = mask[y0 - reach : y0 + reach + 1, x - reach : x + reach + 1]
                tile = cv2.resize(
                    local,
                    None,
                    fx=scale,
                    fy=scale,
                    interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR,
                )
                u = (tile.shape[1] - 1) / 2
                v = (tile.shape[0] - 1) / 2
                a, b = rng.randint(-2, 2), rng.randint(-2, 2)
                add(tile, u + a, v + b, WORDS.index(word) + 1, -a, -b)
                angle = rng.random() * np.pi * 2
                radius = rng.uniform(6, 13)
                add(tile, u + np.cos(angle) * radius, v + np.sin(angle) * radius)
            # False high scores frequently came from fragments of a different
            # word at an oversized scale. Sample shifted fragments as background.
            for scale in (0.29, 0.46, 0.63, 0.85, 1.13):
                if 11 < ht * scale < 23:
                    continue
                local = mask[y0 - 72 : y0 + 73, x - 90 : x + 91]
                if local.shape != (145, 181):
                    continue
                tile = cv2.resize(
                    local,
                    None,
                    fx=scale,
                    fy=scale,
                    interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR,
                )
                for _ in range(6):
                    a = rng.uniform(-1.25, 1.25) * ht * scale
                    b = rng.uniform(-0.66, 0.66) * ht * scale
                    add(tile, tile.shape[1] // 2 + a, tile.shape[0] // 2 + b)
        # Background negatives from the viewport, including unlabelled HUD text.
        for _ in range(4):
            x = rng.randint(24, mask.shape[1] - 25)
            y0 = rng.randint(16, mask.shape[0] - 17)
            if any(abs(x - u) < 30 and abs(y0 - v) < 20 for _, u, v in points):
                continue
            sample = mask[y0 - 15 : y0 + 16, x - 23 : x + 24]
            if np.mean(sample) > 12:
                continue
            add(mask, x, y0)
    print(
        "frames", count, "windows", len(yclass), collections.Counter(yclass), flush=True
    )
    return (
        mx.array(np.stack(inputs)[:, :, :, None]),
        mx.array(yclass),
        mx.array(np.array(offset, np.float32)),
    )


def loss(m, x, y, offset):
    scores, d = m(x)
    ce = nn.losses.cross_entropy(scores[:, 0, 0], y)
    dist = mx.sum((d[:, 0, 0] - offset) ** 2, axis=-1)
    return mx.mean(ce + 0.04 * dist * (y != 0))


def fit(epochs=24):
    mx.random.seed(301)
    data = prepare()
    m = Glyph()
    opt = AdamW(0.002, weight_decay=0.01)
    fn = nn.value_and_grad(m, loss)
    for epoch in range(1, epochs + 1):
        guard()
        t = time.monotonic()
        if epoch == 17:
            opt.learning_rate = 0.0004
        idx = mx.random.permutation(len(data[0]))
        losses = []
        for i in range(0, len(idx), 128):
            batch = [a[idx[i : i + 128]] for a in data]
            val, g = fn(m, *batch)
            opt.update(m, g)
            mx.eval(m.parameters(), opt.state, val)
            losses.append(val.item())
        if epoch in [8, 16, 24]:
            m.save_weights("glyph%d.safetensors" % epoch)
        print(
            epoch,
            round(float(np.mean(losses)), 5),
            round(mx.get_peak_memory() / 2**30, 3),
            round(time.monotonic() - t, 2),
            flush=True,
        )


if __name__ == "__main__":
    fit()
