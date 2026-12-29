"""Full-screen word proposals and a learned visual classifier with local refinement."""

from functools import lru_cache

import cv2
import mlx.core as mx
import mlx.nn as nn
import numpy as np

from glyph_actor import WORDS

# Keep the original label order for older checkpoints. The last label is the
# drag source and is never actionable as a destination.
PANEL_WORDS = WORDS[:-1] + (
    "重试",
    "重连",
    "连接",
    "关闭",
    "退出",
    "暂停",
    "恢复",
    "进入",
    "加入",
    "准备",
    "保存",
    "设置",
    WORDS[-1],
)


def _continues_run(stats, x, y, w, h):
    """Reject fragments when a neighbouring glyph shares the line and scale."""
    if h < 17 or len(stats) < 2:
        return False
    # Undo the 9 by 5 dilation when measuring inter-glyph whitespace.
    left, top, width, height, _ = stats.T
    gap = np.maximum(left - (x + w), x - (left + width)) + 8
    aligned = (
        (np.abs(2 * top + height - 2 * y - h) <= 0.48 * h)
        & (height >= 0.68 * h)
        & (height <= 1.36 * h)
    )
    letter = (width - 8 >= 0.30 * (h - 4)) & (width - 8 <= 2.6 * (h - 4))
    return bool(np.any(aligned & letter & (gap > 0) & (gap <= 0.62 * (h - 4))))


def _two_wide_glyphs(ink):
    """A wide run needs a middle separator and no comparable third glyph."""
    h, w = ink.shape
    columns = np.count_nonzero(ink, axis=0)
    central = columns[round(w * 0.44) : round(w * 0.56)]
    if not central.size or central.min() > int(0.09 * h):
        return False
    # Three ordinary fullwidth characters tend to have two evenly spaced gaps.
    thirds = [columns[round(w * f) - 1 : round(w * f) + 2] for f in (1 / 3, 2 / 3)]
    return not all(np.any(span == 0) for span in thirds)


def proposals(bgr, *, whole=False, wide=False):
    """Extract whole runs in either polarity without using the goal, page or cursor."""
    for dark in (False, True):
        if dark:
            gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            mask = cv2.inRange(gray, 0, 156)
        else:
            mask = cv2.inRange(bgr, (155,) * 3, (255,) * 3)
        blobs = cv2.dilate(mask, np.ones((5, 9), np.uint8))
        stats = cv2.connectedComponentsWithStats(blobs, connectivity=8)[2][1:]
        for x, y, w, h, area in stats:
            if not (
                12 <= h <= 78
                and 1.15 * h < w < (4.7 if wide else 3.2) * h
                and area >= 136
            ):
                continue
            region = mask[y : y + h, x : x + w]
            a, b, width, height = cv2.boundingRect(region)
            if (
                height < 8
                or not 1.49 * height <= width <= (4.4 if wide else 2.64) * height
            ):
                continue
            if width > 2.64 * height and not _two_wide_glyphs(
                region[b : b + height, a : a + width]
            ):
                continue
            fraction = cv2.countNonZero(region) / (width * height)
            if not 0.11 <= fraction <= 0.78:
                continue
            if whole and _continues_run(stats, x, y, w, h):
                continue
            patch = bgr[y : y + h, x : x + w]
            if dark:
                # Reject outlines and shadows without a light background.
                if np.mean(patch[0]) < 150 or np.mean(patch[-1]) < 150:
                    continue
                contrast = 255 - gray[y : y + h, x : x + w]
            else:
                contrast = np.min(patch, axis=2)
            soft = np.clip(
                (contrast.astype(np.float32) - (37 if dark else 85)) * 1.6, 0, 255
            ).astype(np.uint8)
            tile = np.stack((region, soft), axis=-1)[b : b + height, a : a + width]
            tile = cv2.resize(tile, (40, 20), interpolation=cv2.INTER_AREA)
            yield (
                tile,
                (float(x + a + width / 2), float(y + b + height / 2), float(height)),
            )


class Reader(nn.Module):
    def __init__(self, *, expanded=False):
        super().__init__()
        self.words = PANEL_WORDS if expanded else WORDS
        self.version = "glyph32" if expanded else "glyph31"
        self.net = nn.Sequential(
            nn.Conv2d(2, 16, 3, 1, 1),
            nn.GELU(),
            nn.Conv2d(16, 24, 3, 2, 1),
            nn.GELU(),
            nn.Conv2d(24, 32, 3, 2, 1),
            nn.GELU(),
            nn.Conv2d(32, 40, 3),
            nn.GELU(),
            lambda x: x.reshape(x.shape[0], -1),
            nn.Linear(960, 96),
            nn.GELU(),
            nn.Linear(96, len(self.words) + 2),
        )

    def __call__(self, x):
        r = self.net(x.astype(mx.float32) / 255.0)
        return r[:, :-2], 0.22 * mx.tanh(r[:, -2:])


@lru_cache(maxsize=2)
def load(path, *, expanded=False, wide=False):
    if wide and not expanded:
        raise ValueError("wide runs require the expanded reader")
    model = Reader(expanded=expanded)
    model.wide = wide
    model.load_weights(str(path))
    model.eval()
    return model


def classify(model, tiles):
    logits, d = model(mx.array(tiles))
    return np.asarray(mx.sigmoid(logits)), np.asarray(d)


def decode(positions, scores, offsets, labels, words=WORDS):
    best = {}
    for name in labels:
        col = words.index(name)
        rank = np.argsort(scores[:, col])
        i = rank[-1]
        prob = float(scores[i, col])
        # Do not silently choose between two plausible copies of a word.
        if (
            len(rank) > 1
            and scores[rank[-2], col] > 0.50
            or np.argmax(scores[i]) != col
        ):
            prob = 0.0
        x, y, h = positions[i]
        dx, dy = offsets[i]
        best[name] = prob, float(x + h * dx), float(y + h * dy)
    return best


def locate(model, im, labels):
    candidates = list(
        proposals(
            im,
            whole=getattr(model, "version", "") == "glyph32",
            wide=getattr(model, "wide", False),
        )
    )
    if not candidates or len(candidates) > 192:
        return {name: (0.0, 0.0, 0.0) for name in labels}
    tiles, positions = zip(*candidates)
    return decode(
        positions,
        *classify(model, np.stack(tiles)),
        labels,
        getattr(model, "words", WORDS),
    )


def action(model, cursor, im, marked, label, drag=False, threshold=0.995):
    from button_actor import locate as find_cursor

    if label not in getattr(model, "words", WORDS)[:-1] or marked.shape != im.shape:
        return None, {}
    labels = ["飞船", label] if drag else [label]
    point = locate(model, im, labels)
    minimum = min(q[0] for q in point.values())
    info = dict(
        reader=getattr(model, "version", "glyph31"),
        probability=round(minimum, 6),
        reason="low_word_confidence",
    )
    if not minimum >= threshold:
        return None, info
    x, y, conf = find_cursor(cursor, marked)
    if not np.isfinite(x + y + conf):
        info["reason"] = "cursor"
        return None, info
    _, u, v = point[labels[0]]
    cmd = dict(act=True, dx=round(u - x), dy=round(v - y), drag=None)
    if drag:
        _, a, b = point[label]
        cmd["drag"] = [round(a - u), round(b - v)]
    info["reason"] = "predicted"
    return cmd, info
