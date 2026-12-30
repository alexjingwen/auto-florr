"""A visual exemplar is the only additional input. Its location is not encoded."""

import base64
import cv2
import numpy as np
from pathlib import Path


def proposals(im):
    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    side = min(im.shape[:2])
    circles = cv2.HoughCircles(
        gray,
        cv2.HOUGH_GRADIENT,
        1,
        side * 0.043,
        param1=55,
        param2=23,
        minRadius=round(side * 0.02),
        maxRadius=round(side * 0.046),
    )
    if circles is None:
        return []
    out = []
    for x, y, r in circles[0]:
        if not (r < x < im.shape[1] - r and r < y < im.shape[0] - r):
            continue
        tile = cv2.getRectSubPix(im, (round(3 * r), round(3 * r)), (x, y))
        out.append(
            (
                [round(float(x)), round(float(y))],
                cv2.resize(tile, (84, 84), interpolation=cv2.INTER_AREA),
            )
        )
    return out


def feature(tile):
    return cv2.resize(tile, (24, 24), interpolation=cv2.INTER_AREA)


def serialize(tile):
    return base64.b64encode(feature(tile).tobytes()).decode()


def predict(model, image, start, spec, cfg):
    from policy49 import act
    from match50 import features

    if not hasattr(model, "metric"):
        model.metric = np.load(Path(cfg["dir"]) / "support-1.npz")["coef"]
    ref = np.frombuffer(base64.b64decode(spec["reference"]), dtype=np.uint8).reshape(
        1, 24, 24, 3
    )
    candidates = proposals(image)
    point = None
    if candidates:
        chips = np.stack([feature(t) for xy, t in candidates])
        scores = features(chips, ref)[:, 0] @ model.metric[:-1] + model.metric[-1]
        if scores.max() > 0:
            point = candidates[scores.argmax()][0]
    # Let the trained two-stage gesture head choose approach or press. A stationary
    # gesture has the same visual object at both ends. The driver owns key release.
    return act(
        model.gate, model.meta, dict(source=point, end=point), start, "source", "end"
    )
