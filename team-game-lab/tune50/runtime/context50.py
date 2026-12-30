"""Appearance of the surrounding panel without absolute pixel position."""

import cv2
import numpy as np


def context(im, boxes):
    rows = []
    for x, y, w, h, _ in boxes:
        crops = []
        for factor in (1.45, 2.4):
            img = cv2.getRectSubPix(
                im, (round(w * factor), round(h * factor)), (float(x), float(y))
            )
            grid = (
                cv2.resize(img, (8, 8), interpolation=cv2.INTER_AREA).astype(np.float32)
                / 255
            )
            ring = np.concatenate([grid[0], grid[-1], grid[1:-1, 0], grid[1:-1, -1]])
            crops.extend([ring.mean(0), ring.std(0), ring.min(0), ring.max(0)])
            for strip in [grid[0], grid[-1], grid[:, 0], grid[:, -1]]:
                crops.extend([strip.mean(0), strip.std(0)])
        rows.append(np.concatenate(crops))
    return np.asarray(rows, "f").reshape(-1, 72)


def rescore(logits, features, coef):
    relevance = features @ coef[:-1] + coef[-1]
    return np.minimum(logits, relevance[:, None])


def neighbors(boxes, local):
    # Pool neighbors by distance in units of the tile size. No screen location.
    centers = boxes[:, :2]
    d = np.linalg.norm(
        (centers[:, None] - centers[None]) / np.maximum(boxes[:, None, 2:4], 1), axis=2
    )
    order = d.argsort(1)
    z = [local]
    for k in (3, 6, 12):
        ids = order[:, 1 : k + 1]
        if ids.size:
            z.extend(
                [
                    np.tanh(local[ids] / 6).mean(1),
                    local[ids].mean(1),
                    local[ids].max(1),
                    np.take_along_axis(d, ids, axis=1).mean(1),
                ]
            )
        else:
            z.extend([np.zeros(len(boxes))] * 4)
    return np.column_stack(z)


def support(boxes, feat, base, coef):
    local = feat @ base[:-1] + base[-1]
    return neighbors(boxes, local) @ coef[:-1] + coef[-1]


def panel_summary(values):
    pooled = np.logaddexp(0, values)
    v = np.pad(np.sort(pooled)[::-1], (0, 12))[:12]
    return np.array(
        [v.mean(), v.std(), v[0], v[2], v[5], v[10], np.log1p(pooled.sum())]
    )


class PanelMatcher:
    def __init__(self, folder, pooled=False):
        self.panel = np.load(folder / "panel50.npy") if pooled else None
        from match50 import Matcher

        self.visual = Matcher(folder / "support-3.npz")
        self.labels = self.visual.labels
        self.base = np.load(folder / "context-10.npy")
        self.coef = np.load(folder / "neighbor-10.npy")

    def locate(self, im, boxes, xy, rgb, names):
        result = dict.fromkeys(names)
        known = [n for n in names if n in self.labels]
        if not len(boxes) or not known:
            return result
        score = self.visual.predict(rgb, known)
        confidence = support(boxes, context(im, boxes), self.base, self.coef)
        if (
            self.panel is not None
            and panel_summary(confidence) @ self.panel[:-1] + self.panel[-1] <= 0
        ):
            return result
        score[confidence <= 0] = -1e6
        for j, n in enumerate(known):
            i = score[:, j].argmax()
            if score[i, j] > 0:
                result[n] = xy[i].tolist()
        return result
