"""只供采集训练示范。使用整帧像素、目标文字和动作类型，禁止在评估策略中导入。"""

import re

import cv2
import numpy as np

from demo import WORDS, _LEXICON, _dictionary, _feature, _runs


def _read(bgr, wide):
    # 彩色纹理偶尔会形成与字形相似的二值轮廓。要求字上、字下有足够灰度差。
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    for lo, hi in ((158, 255), (0, 118)):
        mask = cv2.inRange(bgr, (lo,) * 3, (hi,) * 3)
        for group, (x, y) in _runs(mask):
            h, w = group.shape
            u, v = x - w // 2, y - h // 2
            patch = gray[v : v + h, u : u + w]
            contrast = float(patch[group != 0].mean() - patch[group == 0].mean())
            if (contrast if lo else -contrast) < 52:
                continue
            scores = np.einsum("if,f->i", _dictionary(wide), _feature(group))
            scores = scores.reshape(-1, len(_LEXICON)).max(axis=0)
            runner, best = np.argsort(scores)[-2:]
            if scores[best] < 0.88 or scores[best] - scores[runner] < 0.017:
                continue
            yield _LEXICON[best], (x, y), bool(lo), h


def aim(bgr, goal, drag, wide=False):
    """点击返回 (目标, None)，拖放返回 (飞船, 目标)，未经确认返回 (None, None)。"""
    matches = re.findall("|".join(WORDS[:-1]), goal)
    if len(matches) != 1:
        return None, None
    labels = list(_read(bgr, wide))
    dests = [row for row in labels if row[0] == matches[0]]
    if len(dests) != 1:
        return None, None
    _, dest, light, height = dests[0]
    if not drag:
        return dest, None
    ships = [
        p
        for name, p, bright, h in labels
        if name == "飞船"
        and bright == light
        and abs(h - height) <= max(3, height * 0.25)
    ]
    if len(ships) != 1:
        return None, None
    return ships[0], dest
