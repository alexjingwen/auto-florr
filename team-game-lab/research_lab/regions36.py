"""视觉候选 + 独立读字。复核器看不到目标词、光标起点或候选的屏幕位置。"""

import hashlib
import json
import random

import cv2
import numpy as np

from local36 import ask


def proposals(im):
    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 25, 65)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    boxes = []
    for c in cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(c)
        if h < 21 or w < 54 or not 1.2 <= w / h <= 8 or w * h > gray.size * 0.22:
            continue
        if cv2.contourArea(c) < 0.76 * w * h:
            continue
        boxes.append((x, y, w, h))
    out = []
    for x, y, w, h in sorted(boxes, key=lambda b: -b[2] * b[3]):
        if any(
            abs(x + w / 2 - a - u / 2) < 0.3 * min(w, u)
            and abs(y + h / 2 - b - v / 2) < 0.3 * min(h, v)
            for a, b, u, v in out
        ):
            continue
        out.append((x, y, w, h))
    if len(out) > 16:
        return []
    random.Random(hashlib.sha256(im).digest()).shuffle(out)
    return out


def sheet(im, boxes):
    views = []
    for i, (x, y, w, h) in enumerate(boxes):
        tile = np.full((120, 408, 3), 238, np.uint8)
        s = min(334 / w, 104 / h)
        img = cv2.resize(
            im[y : y + h, x : x + w],
            (round(w * s), round(h * s)),
            interpolation=cv2.INTER_CUBIC,
        )
        a, b = 234 - img.shape[1] // 2, 60 - img.shape[0] // 2
        tile[b : b + img.shape[0], a : a + img.shape[1]] = img
        cv2.putText(
            tile,
            chr(65 + i),
            (14, 74),
            cv2.FONT_HERSHEY_DUPLEX,
            1.1,
            (40, 40, 40),
            2,
            cv2.LINE_AA,
        )
        views.append(tile)
    if len(views) % 2:
        views.append(np.full_like(views[0], 238))
    return np.vstack([np.hstack(views[j : j + 2]) for j in range(0, len(views), 2)])


PROMPT = "逐个转录图中每个按钮的完整中文，包含前缀和后缀，禁止删字和联想。只输出紧凑JSON对象，键为按钮旁大写英文字母，值为完整原文。"


def verify(im, word=None):
    boxes = proposals(im)
    if not boxes:
        return dict(boxes=[], answer="{}", seconds=0.0)
    # 不将用户想点的文字送入转录，避免诱导模型补全缺字。
    result = ask(sheet(im, boxes), PROMPT)
    return dict(boxes=boxes, **result)


def parse(text):
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()

    def unique(pairs):
        if len(pairs) != len(dict(pairs)):
            raise ValueError("duplicate key")
        return dict(pairs)

    obj = json.loads(text, object_pairs_hook=unique)
    if not isinstance(obj, dict):
        raise ValueError("object required")
    return obj


def select(boxes, labels, word):
    if set(labels) != {chr(65 + i) for i in range(len(boxes))} or not all(
        isinstance(s, str) for s in labels.values()
    ):
        raise ValueError("incomplete transcription")
    hits = [k for k, v in labels.items() if v.strip() == word]
    if len(hits) != 1:
        return None
    x, y, w, h = boxes[ord(hits[0]) - 65]
    return (x + w / 2, y + h / 2)


if __name__ == "__main__":
    from lab36 import ARTIFACTS

    dev = ARTIFACTS / "round35"
    for r in json.loads((dev / "dev.json").read_text()):
        s = r["scenario"]
        if not s["scene"].startswith("menu"):
            continue
        im = cv2.imread(str(dev / (str(s["seed"]) + ".png")))
        print(len(proposals(im)), end=" ")
    print()
