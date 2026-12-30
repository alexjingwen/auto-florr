"""Visual hypotheses from the frozen Lumine2 backbone, augmented with local shapes."""

import cv2
import numpy as np
import mlx.core as mx
import link_reader as L


def encode(vision, im, z=None):
    h, w = im.shape[:2]
    rgb = L.pixels(im)
    if z is None:
        z = L.encode(vision.v, rgb)
    a, b = vision.g(mx.array(rgb)[None], z[None])
    return np.array(
        L.decode(np.asarray(a[0]), np.asarray(b[0]), range(len(L.roles)), w, h), "f"
    )


def regions(im):
    h, w = im.shape[:2]
    # No absolute position or UI theme filter. Both the contour boundary and
    # its inner edge can propose a card, so merge close duplicate outlines.
    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    shapes = []
    for a in [
        cv2.Canny(gray, 26, 64),
        cv2.Canny(cv2.cvtColor(im, cv2.COLOR_BGR2HSV)[:, :, 1], 32, 80),
    ]:
        contours = cv2.findContours(a, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]
        for c in contours:
            x, y, r, s = cv2.boundingRect(c)
            if (
                min(r, s) < min(h, w) * 0.022
                or max(r, s) > min(h, w) * 0.25
                or min(r, s) < 0.6 * max(r, s)
            ):
                continue
            fill = abs(cv2.contourArea(c)) / (r * s)
            if fill < 0.48:
                continue
            shapes.append((x + r / 2, y + s / 2, r, s, fill))
    kernel = np.ones((3, 3), np.uint8)
    gradients = cv2.morphologyEx(im, cv2.MORPH_GRADIENT, kernel)
    flat = (
        np.maximum(cv2.max(gradients[:, :, 0], gradients[:, :, 1]), gradients[:, :, 2])
        < 16
    ).astype("uint8")
    for x, y, r, s, pixels in cv2.connectedComponentsWithStats(flat)[2][1:]:
        if (
            min(r, s) < min(h, w) * 0.022
            or max(r, s) > min(h, w) * 0.25
            or min(r, s) < 0.72 * max(r, s)
        ):
            continue
        if pixels > 0.22 * r * s:
            shapes.append((x + r / 2, y + s / 2, r + 2, s + 2, pixels / (r * s)))
    boxes = []
    for x, y, r, s, f in sorted(
        shapes,
        key=lambda z: (
            abs(np.log(z[2] / z[3])) * 0.8
            - (z[2] * z[3]) ** 0.5 / min(h, w) * 2
            - z[4] * 0.1
        ),
    ):
        if not any(
            abs(x - i) < r * 0.22 and abs(y - j) < s * 0.22 for i, j, *_ in boxes
        ):
            boxes.append([x, y, r, s, f])
    return np.array(boxes, dtype="f").reshape(-1, 5)


def describe(im, prior, tolerance=0.16, boxes=None):
    h, w = im.shape[:2]
    outlines = regions(im) if boxes is None else boxes
    n = len(prior)
    rects = np.concatenate(
        (
            np.column_stack(
                [prior[:, :2], np.full((n, 2), min(h, w) * 0.06), np.zeros(n)]
            ),
            outlines,
        )
    )
    ctr = rects[:, :2]
    scale = rects[:, 2:4]
    delta = (ctr[None] - ctr[:, None]) / scale[:, None]
    matches = (np.abs(np.log(scale[None] / scale[:, None])) < tolerance).all(2)
    matches[:n] = False
    matches[:, :n] = False
    row = matches & (abs(delta[:, :, 1]) < 0.17)
    col = matches & (abs(delta[:, :, 0]) < 0.17)
    geom = [scale[:, 0] / min(h, w) * 10, scale[:, 1] / min(h, w) * 10, rects[:, 4]]
    for axis, mask in enumerate([row, col]):
        # Learn ordinal references using connected rows and columns; unrelated
        # controls at the same height should not shift the apparent order.
        reach = (
            mask
            & (np.abs(delta[:, :, axis]) < 1.65)
            & (np.abs(delta[:, :, axis]) > 0.65)
        )
        for _ in range(3):
            reach |= (reach.astype("f") @ reach.astype("f").T) > 0
        lower = ((delta[:, :, axis] < -0.4) & reach).sum(1)
        higher = ((delta[:, :, axis] > 0.4) & reach).sum(1)
        geom.extend(
            [
                np.minimum(lower, 10) / 5,
                np.minimum(higher, 10) / 5,
                lower / (1 + lower + higher),
            ]
        )
        geom.extend((lower == i).astype("f") for i in range(7))
    geom = np.stack(geom, 1)
    geom[:n] = 0
    shape = (len(ctr), n)
    link = np.zeros(shape, "f")
    link[np.arange(n), np.arange(n)] = 1
    confidence = link * np.clip(prior[:, 2] / 10, -3, 3)
    tiles = []
    for (x, y), (r, s) in zip(ctr, scale):
        patch = cv2.getRectSubPix(
            im, (max(1, round(r)), max(1, round(s))), (float(x), float(y))
        )
        tiles.append(cv2.resize(patch, (24, 24), interpolation=cv2.INTER_AREA))
    return (
        np.rint(ctr).astype("i"),
        np.asarray(tiles, "uint8"),
        np.column_stack([link, confidence, geom]).astype("f"),
    )
