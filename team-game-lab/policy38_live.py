"""Conditional whole-word reader. Only same-frame screenshots and a label enter the model."""

import json
import math
import struct
import subprocess
from functools import lru_cache

import cv2
import mlx.core as mx
import numpy as np
import word_actor


def descriptor(gray, x, y):
    patch = cv2.getRectSubPix(gray, (45, 45), (float(x), float(y))).astype(np.float32)
    gx = cv2.Sobel(patch, cv2.CV_32F, 1, 0)
    gy = cv2.Sobel(patch, cv2.CV_32F, 0, 1)
    g = np.stack((gx, gy), -1)
    return g


def compare(g, h):
    # 局部偏移解码可能存在亚像素误差，允许在小范围内对齐。
    return float(cv2.matchTemplate(h, g[4:-4, 4:-4], cv2.TM_CCORR_NORMED).max())


def consistency(net, gray, x, y):
    x = int(round(x))
    y = int(round(y))
    # 比较 4 像素步长的全部平移相位，观测模型对同一目标的预测一致性。
    loc = np.arange(30, 34)
    u, v = np.meshgrid(loc, loc)
    u, v = u.ravel(), v.ravel()
    ims = np.stack(
        [
            cv2.getRectSubPix(
                gray, (64, 64), (float(x - i + 31.5), float(y - j + 31.5))
            )
            for i, j in zip(u, v)
        ]
    )
    z = np.asarray(net(mx.array(ims[..., None])))
    a, b = np.divmod(z[..., 0].reshape(len(ims), -1).argmax(axis=1), z.shape[2])
    s, dx, dy = z[np.arange(len(ims)), a, b].T
    dist = np.hypot((b + dx) * 4 - u, (a + dy) * 4 - v)
    return (dist, s)


def scan(net, gray):
    z = net(mx.array(gray[None, ..., None]))[0]
    prob = float(mx.max(mx.softmax(z[:, :, 0].reshape(-1))).item())
    out = np.asarray(z)
    heat = out[:, :, 0].copy()
    peaks = []
    for _ in range(2):
        a, b = divmod(int(heat.argmax()), heat.shape[1])
        score = float(heat[a, b])
        dx, dy = out[a, b, 1:]
        x, y = float((b + dx) * 4), float((a + dy) * 4)
        heat[max(0, a - 12) : a + 13, max(0, b - 12) : b + 13] = -np.inf
        if not np.isfinite([score, x, y]).all():
            raise ValueError("光标候选非有限或不足两处")
        peaks.append((x, y, score))
    x, y, top = peaks[0]
    x2, y2, second = peaks[1]
    similarity = compare(descriptor(gray, x, y), descriptor(gray, x2, y2))
    first_votes = consistency(net, gray, x, y)
    other_votes = consistency(net, gray, x2, y2)
    return (x, y), (prob, top, second, similarity, first_votes, other_votes)


def count(votes):
    dist, scores = votes
    return int(np.count_nonzero((dist <= 4) & (scores >= 8)))


def accept(stats):
    prob, top, second, similarity, first, other = stats
    if not np.isfinite([prob, top, second, similarity]).all():
        return False
    return count(first) >= 8 and not (count(other) >= 8 and similarity >= 0.2)


def cursor_location(net, bgr):
    """拒绝时两个位置返回 NaN，第三项保留原始 softmax，不需另加阈值。"""
    if min(bgr.shape[:2]) < 64:
        return float("nan"), float("nan"), 0.0
    try:
        pos, stats = scan(net, cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY))
    except ValueError:
        return float("nan"), float("nan"), 0.0
    if not accept(stats):
        return float("nan"), float("nan"), stats[0]
    return (*pos, stats[0])


def isolate(raw, marked):
    if raw is None or marked is None or raw.shape != marked.shape or raw.ndim != 3:
        return None
    diff = cv2.absdiff(raw, marked)
    mask = cv2.bitwise_not(cv2.inRange(diff, (0, 0, 0), (0, 0, 0)))
    # 原图和叠标图来自同一帧，分离变化区过大或不唯一时直接放弃。
    n = cv2.countNonZero(mask)
    if n < 12 or n > mask.size * 0.01:
        return None
    if cv2.connectedComponents(cv2.dilate(mask, np.ones((9, 9), np.uint8)))[0] != 2:
        return None
    clean = np.full_like(marked, 127)
    cv2.copyTo(marked, cv2.dilate(mask, np.ones((3, 3), np.uint8)), clean)
    return clean


def locate(net, raw, marked):
    clean = isolate(raw, marked)
    if clean is None:
        return float("nan"), float("nan"), 0.0
    return cursor_location(net, clean)


def views(im):
    yield im, 1.0, 1.0
    h, w = im.shape[:2]
    light = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    for scale, gain, offset in (
        (0.8, 1.0, 0.0),
        (1.0, 1.4, -45.0),
        (0.65, 1.15, -17.0),
        (1.22, 1.0, 0.0),
    ):
        g = cv2.resize(light, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        g = np.clip(g.astype(np.float32) * gain + offset, 0, 255).astype(np.uint8)
        yield cv2.cvtColor(g, cv2.COLOR_GRAY2BGR), g.shape[1] / w, g.shape[0] / h


def consensus(points):
    strong = [p for p in points if p[0] >= 0.995]
    if len(strong) < 2:
        return None
    xy = np.array([p[1:] for p in strong])
    center = np.median(xy, axis=0)
    if np.max(np.linalg.norm(xy - center, axis=1)) > 12:
        return None
    return tuple(center.tolist())


def position(reader, im, names):
    points = {k: [] for k in names}
    for view, sx, sy in views(im):
        scored = word_actor.locate(reader, view, names)
        for k, (p, x, y) in scored.items():
            points[k].append((p, x / sx, y / sy))
    return [consensus(points[k]) for k in names]


def select_word(items, label, shape, fast):
    h, w = shape[:2]
    choices = []
    conflict = False
    for r in items:
        text = "".join(r["text"].split())
        a, b, u, v = r["x"] * w, r["y"] * h, r["w"] * w, r["h"] * h
        if not all(map(math.isfinite, [a, b, u, v])) or u <= 0 or v <= 0:
            continue
        if text == label:
            choices.append(((a + u / 2, b + v / 2), r["conf"]))
        elif (
            fast is not None
            and a <= fast[0] <= a + u
            and b <= fast[1] <= b + v
            and (
                len(text) > len(label) or (len(text) == len(label) and r["conf"] >= 0.9)
            )
        ):
            conflict = True
    if len(choices) > 1:
        return None, "duplicate"
    if fast is not None:
        if conflict:
            return None, "conflict"
        if choices and math.dist(choices[0][0], fast) > max(10, 0.02 * w):
            return None, "disagree"
        return fast, "agreed" if choices else "glyph"
    if choices and choices[0][1] >= 0.9:
        return choices[0][0], "ocr"
    return None, "missing"



@lru_cache(maxsize=1)
def models(directory):
    from button_actor import Cursor

    net = Cursor()
    net.load_weights(str(directory / "cursor36.safetensors"))
    net.eval()
    return net, word_actor.load(directory / "glyph32.safetensors", expanded=True, wide=True)


def ocr(directory, im):
    ok, png = cv2.imencode(".png", im)
    if not ok or not 0 < png.size <= 16777216:
        raise ValueError("invalid frame")
    reply = subprocess.run(
        [str(directory / "ocr38")],
        input=struct.pack(">I", png.size) + png.tobytes(),
        capture_output=True, timeout=2.5, check=True,
    )
    items = json.loads(reply.stdout)
    if not isinstance(items, list):
        raise ValueError("invalid OCR")
    return items


def predict(directory, raw, marked, label):
    net, reader = models(directory)
    x, y, confidence = locate(net, raw, marked)
    info = dict(reader="conditional38", cursorConfidence=confidence)
    if not math.isfinite(x + y + confidence):
        return None, dict(info, reason="pointer_rejected")
    target = None
    if label in reader.words[:-1]:
        p, u, v = word_actor.locate(reader, raw, [label])[label]
        info["probability"] = p
        if p >= .995:
            target = (u, v)
    reason = "predicted"
    if target is None:
        fast = position(reader, raw, [label])[0] if label in reader.words[:-1] else None
        try:
            target, reason = select_word(ocr(directory, raw), label, raw.shape, fast)
        except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError):
            return None, dict(info, reason="ocr_unavailable")
    if target is None or not all(map(math.isfinite, target)):
        return None, dict(info, reason=reason)
    return dict(mouse=dict(dx=round(target[0]-x), dy=round(target[1]-y), wheel=0),
                keys_33ms=[["LB"], [], [], [], [], []]), dict(info, reason=reason)
