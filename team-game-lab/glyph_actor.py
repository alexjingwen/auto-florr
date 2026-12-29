"""Translation-equivariant word and click head. No board, UI state or target boxes."""

from functools import lru_cache
import cv2
import numpy as np
import mlx.core as mx
import mlx.nn as nn

WORDS = ("确定", "确认", "取消", "继续", "开始", "返回", "飞船")
SCALES = (0.46, 0.63, 0.85, 1.13)


def image_features(bgr):
    # The same transformation is applied at every pixel of the full viewport.
    light = np.min(bgr, axis=2).astype(np.float32)
    return np.clip((light - 150) * 2.65, 0, 255).astype(np.uint8)


class Glyph(nn.Module):
    def __init__(self):
        super().__init__()
        self.net = nn.Sequential(
            nn.Conv2d(1, 16, 3, 2),
            nn.GELU(),
            nn.Conv2d(16, 28, 3, 2),
            nn.GELU(),
            nn.Conv2d(28, 36, 3),
            nn.GELU(),
            nn.Conv2d(36, 48, (5, 9)),
            nn.GELU(),
            nn.Conv2d(48, len(WORDS) + 3, 1),
        )

    def __call__(self, x):
        y = self.net(x.astype(mx.float32) / 255.0)
        return y[..., :-2], mx.tanh(y[..., -2:]) * 4


@lru_cache(maxsize=1)
def load(path):
    model = Glyph()
    model.load_weights(str(path))
    model.eval()
    return model


def locate(model, im, labels):
    m = image_features(im)
    h, w = m.shape
    best = {label: [] for label in labels}
    for scale in SCALES:
        sm = cv2.resize(
            m,
            None,
            fx=scale,
            fy=scale,
            interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR,
        )
        if sm.shape[0] < 31 or sm.shape[1] < 47:
            continue
        logits, delta = model(mx.array(sm[None, :, :, None]))
        scores = np.asarray(mx.softmax(logits[0], axis=-1))
        offsets = np.asarray(delta[0])
        for name in labels:
            channel = scores[:, :, WORDS.index(name) + 1]
            a, b = np.unravel_index(channel.argmax(), channel.shape)
            dx, dy = offsets[a, b]
            best[name].append(
                (
                    float(channel[a, b]),
                    float((b * 4 + 23 + dx) / scale),
                    float((a * 4 + 15 + dy) / scale),
                )
            )
    return {k: max(v, default=(0.0, 0.0, 0.0)) for k, v in best.items()}


def action(model, cursor, im, marked, label, drag=False, threshold=0.97):
    from button_actor import locate as find_cursor

    if label not in WORDS[:-1]:
        return None, {}
    labels = ["飞船", label] if drag else [label]
    point = locate(model, im, labels)
    minimum = min(q[0] for q in point.values())
    info = dict(
        reader="glyph30", probability=round(minimum, 6), reason="low_word_confidence"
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
