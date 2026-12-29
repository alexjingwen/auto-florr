"""只接受来自一次捕获的原图和叠标图。变化掩码只用于删除背景，位置由模型解码。"""

import cv2
import numpy as np

import quality36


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
    return quality36.locate(net, clean)


def action(reader, cursor, raw, marked, label, drag=False):
    import word_actor

    if label not in reader.words[:-1]:
        return None, dict(reason="unknown_label")
    names = ["飞船", label] if drag else [label]
    pos = word_actor.locate(reader, raw, names)
    if not all(pos[k][0] >= 0.995 for k in names):
        return None, dict(reason="low_word_confidence")
    x, y, p = locate(cursor, raw, marked)
    if not np.isfinite(x + y + p):
        return None, dict(reason="pointer_rejected")
    _, a, b = pos[names[0]]
    delta = None
    if drag:
        _, c, d = pos[label]
        delta = [round(c - a), round(d - b)]
    return dict(act=True, dx=round(a - x), dy=round(b - y), drag=delta), dict(
        reason="predicted", probability=p
    )
