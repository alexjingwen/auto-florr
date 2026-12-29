"""Screen-only chess demonstrator for collection. Excluded from model evaluation."""

import itertools
import re
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

PIECES = dict(zip("王后车象马兵", "♚♛♜♝♞♟"))


def _borders(profile):
    """Fit the eight-square lattice from high-contrast, long straight edges."""
    longest = profile.max(initial=0)
    if longest < 128:
        return None
    peaks = np.flatnonzero(profile >= longest * 0.43)
    runs = np.split(peaks, np.flatnonzero(np.diff(peaks) > 1) + 1)
    if not 7 <= len(runs) <= 64:
        return None
    lines = np.array([run[np.argmax(profile[run])] + 1 for run in runs])
    best, quality = None, 0
    for i, line in enumerate(lines[:-6]):
        for last in lines[i + 6 :]:
            step = (last - line) / 6
            if step < 20 or line < step - 1 or last + step > len(profile) + 2:
                continue
            grid = np.rint(line + step * np.arange(-1, 8)).astype(int)
            gaps = np.min(abs(lines[:, None] - grid[None, :]), axis=0)
            if np.max(gaps[1:-1]) > 1:
                continue
            score = np.sum(gaps <= 1) - 0.01 * np.sum(gaps)
            if score > quality:
                best, quality = grid, score
    return best


def _shape(mask):
    """Normalize foreground silhouettes to remove font bearings and scale."""
    x, y, w, h = cv2.boundingRect(mask)
    if min(w, h) < 10:
        return None
    a = cv2.resize(
        mask[y : y + h, x : x + w].astype(np.float32),
        (32, 32),
        interpolation=cv2.INTER_AREA,
    )
    a = cv2.GaussianBlur(a, (3, 3), 0.65)
    return (a / np.linalg.norm(a)).ravel()


@lru_cache(maxsize=1)
def _glyphs():
    font = ImageFont.truetype("/System/Library/Fonts/Apple Symbols.ttf", 64)
    result = []
    for glyph in PIECES.values():
        mask = Image.new("L", (96, 96))
        ImageDraw.Draw(mask).text((8, 8), glyph, 255, font=font)
        result.append(_shape(np.uint8(np.asarray(mask) >= 128)))
    return np.stack(result)


def _read(bgr):
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    xs = _borders(np.sum(cv2.absdiff(gray[:, 1:], gray[:, :-1]) > 28, axis=0))
    ys = _borders(np.sum(cv2.absdiff(gray[1:], gray[:-1]) > 28, axis=1))
    if xs is None or ys is None or abs(np.ptp(xs) - np.ptp(ys)) > 4:
        return
    glyphs = _glyphs()
    for top, bottom in itertools.pairwise(ys):
        for left, right in itertools.pairwise(xs):
            square = gray[top + 3 : bottom - 3, left + 3 : right - 3]
            if not square.size:
                continue
            dark, light = np.uint8(square < 80), np.uint8(square > 235)
            if np.sum(dark) > np.sum(light):
                side, mask = "黑", dark
            else:
                side, mask = "白", light
            if np.mean(mask) < 0.035:
                continue
            silhouette = _shape(mask)
            if silhouette is None:
                continue
            scores = glyphs @ silhouette
            rank = np.argsort(scores)
            if scores[rank[-1]] < 0.83 or scores[rank[-1]] - scores[rank[-2]] < 0.015:
                continue
            label = side + list(PIECES)[rank[-1]]
            yield label, (int((left + right) // 2), int((top + bottom) // 2))


def aim(bgr, goal):
    """Locate a unique visible pair by name alone, otherwise abstain."""
    labels = re.findall(r"[黑白][王后车象马兵]", goal)
    if len(labels) != 2 or labels[0][0] == labels[1][0]:
        return None, None
    positions = {key: [] for key in labels}
    for key, point in _read(bgr):
        if key in positions:
            positions[key].append(point)
    if any(len(points) != 1 for points in positions.values()):
        return None, None
    return tuple(positions[key][0] for key in labels)
