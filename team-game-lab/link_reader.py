"""Link29 menu proposals on an existing Lumine2 visual tower. No game state."""

from functools import lru_cache

import cv2
import mlx.core as mx
import numpy as np
from mlx import nn

W, H = 704, 448
GH, GW = H // 8, W // 8


def pixels(im):
    return cv2.resize(im, (W, H), interpolation=cv2.INTER_AREA)[:, :, ::-1].copy()


def encode(net, rgb):
    x = rgb.astype(np.float32) / 127.5 - 1
    x = x.reshape(H // 32, 2, 16, W // 32, 2, 16, 3).transpose(0, 3, 1, 4, 6, 2, 5)
    x = np.repeat(x.reshape(-1, 3, 1, 16, 16), 2, axis=2).reshape(-1, 1536)
    z, _ = net(mx.array(x).astype(mx.bfloat16), mx.array([[1, H // 16, W // 16]]))
    return z.reshape(H // 32, W // 32, 4096).astype(mx.float16)


# The instruction selects semantics, never the location. The same tensor predicts all roles.
roles = ["目标", "飞船", "港口", "未翻开的格子", "开始", "继续", "确定"] + [
    c + p for c in "白黑" for p in "后车象马兵"
]


class Link(nn.Module):
    def __init__(self):
        super().__init__()
        self.semantic = nn.Linear(4096, 48)
        self.detail = nn.Sequential(
            nn.Conv2d(3, 12, 5, 2, 2),
            nn.GELU(),
            nn.Conv2d(12, 24, 5, 2, 2),
            nn.GELU(),
            nn.Conv2d(24, 48, 5, 2, 2),
            nn.GELU(),
            nn.Conv2d(48, 48, 3, padding=1),
            nn.GELU(),
        )
        self.join = nn.Conv2d(96, 64, 3, padding=1)
        self.norm = nn.LayerNorm(64)
        self.project = nn.Conv2d(64, len(roles) + 2, 1)

    def __call__(self, rgb, z):
        visual = nn.gelu(self.semantic(mx.fast.rms_norm(z, None, 1e-5)))
        visual = mx.repeat(mx.repeat(visual, 4, axis=1), 4, axis=2)
        pixels = self.detail(rgb.astype(mx.float32) / 127.5 - 1)
        y = self.join(mx.concatenate((visual, pixels), axis=-1))
        y = self.project(nn.gelu(self.norm(y))).reshape(len(rgb), GH * GW, -1)
        return y[:, :, :-2], mx.tanh(y[:, :, -2:]) * 0.6


def decode(scores, delta, channels, w, h):
    result = []
    for c in channels:
        s = scores[:, c]
        i = int(s.argmax())
        a, b = divmod(i, GW)
        x, y = delta[i]
        result.append(
            (float((b + 0.5 + x) * w / GW), float((a + 0.5 + y) * h / GH), float(s[i]))
        )
    return result


menu = ("开始", "继续", "确定")


def pool(z):
    x = mx.fast.rms_norm(z.astype(mx.float32), None, 1e-5)
    return mx.mean(x, axis=(0, 1))


class MenuGate(nn.Module):
    def __init__(self):
        super().__init__()
        self.classify = nn.Linear(4096, 1 + len(menu))

    def __call__(self, x):
        return self.classify(mx.fast.rms_norm(x, None, 1e-5))

    def probability(self, z, label):
        return mx.softmax(self(pool(z)[None]), axis=-1)[0, menu.index(label) + 1].item()


@lru_cache(maxsize=1)
def _heads(directory):
    from button_actor import Cursor

    heads = Link(), MenuGate(), Cursor()
    for model, filename in zip(
        heads, ("link.safetensors", "menu.safetensors", "cursor.safetensors")
    ):
        model.load_weights(str(directory / filename))
        model.eval()
    return heads


def predict(tower, im, label, directory):
    """Use a marked BGR frame and one menu label. Return a relative mouse packet."""
    info = {
        "reader": "link29",
        "reason": "unsupported_label",
        "probability": None,
        "cursorConfidence": None,
        "score": None,
    }
    if label not in menu:
        return None, info
    if (
        not isinstance(im, np.ndarray)
        or im.ndim != 3
        or im.shape[2] != 3
        or not im.size
    ):
        info["reason"] = "invalid_frame"
        return None, info

    from button_actor import locate

    model, gate, cursor = _heads(directory)
    h, w = im.shape[:2]
    rgb = pixels(im)
    z = encode(tower, rgb)
    probability = float(gate.probability(z, label))
    if np.isfinite(probability):
        info["probability"] = probability
    if not np.isfinite(probability) or probability < 0.85:
        info["reason"] = "menu_gate"
        return None, info

    scores, delta = model(mx.array(rgb)[None], z[None])
    [(x, y, score)] = decode(
        np.asarray(scores[0]), np.asarray(delta[0]), [roles.index(label)], w, h
    )
    u, v, certainty = locate(cursor, im)
    if np.isfinite(certainty):
        info["cursorConfidence"] = float(certainty)
    if np.isfinite(score):
        info["score"] = float(score)
    if not np.isfinite(score) or score < 7:
        info["reason"] = "low_score"
        return None, info
    if not np.isfinite(u + v) or not np.isfinite(x + y):
        info["reason"] = "invalid_localization"
        return None, info

    info["reason"] = "proposed"
    return {
        "mouse": {"dx": round(x - u), "dy": round(y - v), "wheel": 0},
        "keys_33ms": [["LB"], [], [], [], [], []],
    }, info
