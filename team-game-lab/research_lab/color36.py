"""检查不同色相且亮度接近的界面。与首次灰度实验分开统计。"""

import hashlib
import json
import os
import random

import cv2
from lab36 import DATA, guard

# 下列项目模块依赖 lab36 初始化的路径。
from judge import decode

from decisions36 import HERE, click, cursor, model
from florr36 import observed, originals
from local36 import ask
from regions36 import PROMPT, parse, proposals, select, sheet


def color_boxes(im, *, limit=16):
    light, a, b = cv2.split(cv2.cvtColor(im, cv2.COLOR_BGR2LAB))
    raw = []
    for channel in (light, a, b):
        edge = cv2.Canny(channel, 25, 65)
        for c in cv2.findContours(edge, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]:
            x, y, w, h = cv2.boundingRect(c)
            if h < 16 or w < 36 or not 1.2 <= w / h <= 8 or w * h > channel.size * 0.22:
                continue
            if cv2.contourArea(c) < 0.80 * w * h:
                continue
            raw.append((x, y, w, h))
    out = []
    for x, y, w, h in sorted(raw, key=lambda v: -v[2] * v[3]):
        if any(
            abs(x + w / 2 - u - s / 2) < min(s, w) * 0.32
            and abs(y + h / 2 - v - t / 2) < min(h, t) * 0.32
            for u, v, s, t in out
        ):
            continue
        out.append((x, y, w, h))
    if len(out) > limit:
        return []
    random.Random(hashlib.sha256(im).digest()).shuffle(out)
    return out


def coverage(batches):
    counter = {}
    for group, im, box in batches:
        _, x, y, w, h = box
        stats = counter.setdefault(group, dict(count=0, gray=0, color=0))
        stats["count"] += 1
        for key, method in [("gray", proposals), ("color", color_boxes)]:
            candidates = method(im)
            stats[key] += int(
                any(
                    x <= a + u / 2 < x + w and y <= b + v / 2 < y + h
                    for a, b, u, v in candidates
                )
            )
    return counter


def evaluate():
    def frames():
        for m, box, pos, d in observed():
            yield "history", m, box
        for im, box, d in originals():
            yield "unmarked", im, box

    summary = coverage(frames())
    print(summary, flush=True)
    net = model(HERE / "cursor36.safetensors")
    attempts = []
    for im, box, start, digest in observed():
        guard()
        dest = DATA / ("color-" + digest + ".json")
        boxes = color_boxes(im)
        if dest.exists():
            result = json.loads(dest.read_text())
            if result["boxes"] != [list(b) for b in boxes]:
                raise ValueError("box change")
        else:
            result = (
                dict(boxes=boxes, **ask(sheet(im, boxes), PROMPT))
                if boxes
                else dict(boxes=[], answer="{}", seconds=0.0)
            )
            dest.write_text(json.dumps(result, ensure_ascii=False))
        x, y, prob = cursor(im, net)
        try:
            labels = parse(result["answer"])
            point = select(boxes, labels, "确定")
            cmd = decode(click(point, (x, y)))
        except (ValueError, TypeError):
            cmd = None
        _, u, v, w, h = box
        if not cmd:
            outcome = "invalid"
        elif not any(cmd["keys"]):
            outcome = "idle"
        elif u <= start[0] + cmd["dx"] < u + w and v <= start[1] + cmd["dy"] < v + h:
            outcome = "ok"
        else:
            outcome = "miss"
        attempts.append(outcome)
        print(len(attempts), outcome, len(boxes), flush=True)
    summary["color_replay"] = {k: attempts.count(k) for k in set(attempts)}
    (DATA / "color.json").write_text(json.dumps(summary, indent=2))


if __name__ == "__main__":
    os.umask(0o077)
    evaluate()
