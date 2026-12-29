"""对多种缩放和灰度变换下的整词识别做一致性检查。"""

from concurrent.futures import ThreadPoolExecutor
import math
import cv2, numpy as np
from env38 import D, SOURCE, guard
import multi36, isolate36, word_actor
from panels38 import groups
from paths34 import APP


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


class Actor:
    def __init__(self):
        self.cursor = multi36.model(SOURCE / "research36/cursor36.safetensors")
        self.reader = word_actor.load(
            SOURCE / "link32/glyph32.safetensors", expanded=True, wide=True
        )
        self.n = 0

    def __call__(self, im, marked, label, drag):
        self.n += 1
        if self.n % 8 == 1:
            guard()
        names = ["飞船", label] if drag else [label]

        def abstain(reason):
            return dict(act=False, diagnostics=dict(reason=reason))

        if label not in self.reader.words[:-1]:
            return abstain("unknown_label")
        points = position(self.reader, im, names)
        if any(p is None for p in points):
            return abstain("no_consensus")
        x, y, _ = isolate36.locate(self.cursor, im, marked)
        if not math.isfinite(x + y):
            return abstain("cursor")
        a, b = points[0]
        delta = [round(points[1][0] - a), round(points[1][1] - b)] if drag else None
        return dict(
            act=True,
            dx=round(a - x),
            dy=round(b - y),
            drag=delta,
            diagnostics=dict(reason="consensus"),
        )


def run():
    multi36.DEST = D / "multi"
    driver = multi36.load_arena()
    with ThreadPoolExecutor(max_workers=1) as pool:
        actor = pool.submit(Actor).result()

        def step(*args):
            return pool.submit(actor, *args).result()

        driver.run("votes", groups("votes"), step, (APP / "ego/adaptive.mjs").as_uri())


if __name__ == "__main__":
    run()
