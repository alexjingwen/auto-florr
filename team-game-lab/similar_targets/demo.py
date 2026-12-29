"""Screen-only demonstration collector. Do not import for model evaluation."""

import re
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

WORDS = ("确定", "确认", "取消", "继续", "开始", "返回", "飞船")


def _feature(mask):
    """Align the silhouette of a text run, preserving both glyphs."""
    x, y, w, h = cv2.boundingRect(mask)
    region = mask[y : y + h, x : x + w].astype(np.float32)
    region = cv2.resize(region, (64, 32), interpolation=cv2.INTER_AREA)
    region = cv2.GaussianBlur(region, (5, 5), 1.1)
    return (region / np.linalg.norm(region)).ravel()


@lru_cache(maxsize=1)
def _dictionary():
    rows = []
    for path, index in (
        ("/System/Library/Fonts/STHeiti Medium.ttc", 1),
        ("/System/Library/Fonts/STHeiti Light.ttc", 1),
        ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", 0),
    ):
        for size in (30, 36):
            font = ImageFont.truetype(path, size, index=index)
            for word in WORDS:
                image = Image.new("L", (110, 75))
                ImageDraw.Draw(image).text((8, 8), word, 255, font=font)
                rows.append(_feature(np.uint8(np.asarray(image) > 100)))
    return np.stack(rows)


def _read(bgr):
    # Select high-contrast bright lettering. The rest of the interface is colored.
    mask = cv2.inRange(bgr, (197, 197, 197), (255, 255, 255))
    if not cv2.countNonZero(mask):
        return
    scale = min(1.0, bgr.shape[1] / 1000, bgr.shape[0] / 690)
    span = max(3, round(7 * scale)) | 1
    blobs = cv2.dilate(mask, np.ones((span, span * 2 + 1), np.uint8))
    regions = cv2.connectedComponentsWithStats(blobs, connectivity=8)[2][1:]
    for x, y, w, h, area in regions:
        if area < 240 * scale**2 or not 1.3 < w / h < 3.3:
            continue
        scores = (
            (_dictionary() @ _feature(mask[y : y + h, x : x + w]))
            .reshape(-1, len(WORDS))
            .max(axis=0)
        )
        runner_up, best = np.argsort(scores)[-2:]
        if scores[best] < 0.67 or scores[best] - scores[runner_up] < 0.025:
            continue
        yield WORDS[best], (int(x + w // 2), int(y + h // 2))


def aim(bgr, goal):
    """Return a click, a drag pair, or an abstention using pixels and words only."""
    matches = re.findall("|".join(WORDS[:-1]), goal)
    if len(matches) != 1:
        return None, None
    labels = list(_read(bgr))
    dests = [p for w, p in labels if w == matches[0]]
    ships = [p for w, p in labels if w == "飞船"]
    if len(dests) != 1 or len(ships) > 1:
        return None, None
    if ships:
        return ships[0], dests[0]
    return dests[0], None
