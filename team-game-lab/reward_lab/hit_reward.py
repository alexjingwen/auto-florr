"""Offline evaluation on integer browser pixels. All rectangles include both endpoints."""

import math


def distance(point, box):
    x, y = point
    l, t, r, b = box
    if r < l or b < t or not all(math.isfinite(v) for v in (*point, *box)):
        raise ValueError("invalid point or bounds")
    return math.hypot(max(l - x, 0, x - r), max(t - y, 0, y - b))


def click_reward(point, box, others=()):
    if point is None:
        return 1.0 if box is None else -1.0
    if box is None or any(distance(point, other) == 0 for other in others):
        return -1.5
    gap = distance(point, box)
    if gap == 0:
        return 1.0
    l, t, r, b = box
    scale = min(r - l + 1, b - t + 1) / 2.0
    return -1.5 * gap / (scale + gap)


def region_loss(pred, bounds):
    """1 - click reward for isolated targets. Zero inside, no attraction to center."""
    import mlx.core as mx

    lo, hi = bounds[:, :2], bounds[:, 2:]
    delta = mx.maximum(0, mx.maximum(lo - pred, pred - hi))
    squared = mx.sum(delta * delta, axis=-1)
    # The inactive branch also participates in autodiff. Avoid sqrt'(0).
    gap = mx.sqrt(mx.where(squared > 0, squared, 1.0))
    scale = mx.min(hi - lo + 1, axis=-1) * 0.5
    return mx.where(squared > 0, 1.0 + 1.5 * gap / (gap + scale), 0.0)
