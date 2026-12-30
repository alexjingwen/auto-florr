from run44 import D
import visual43 as V
import numpy as np
import cv2
import json
from florr_actor import draw_cursor
from collections import Counter
import hashlib


def key(im):
    return hashlib.sha256(im.tobytes()).hexdigest()


dest = D / "vary"
dest.mkdir(exist_ok=True)
excluded = {key(cv2.imread(str(p))) for p in (D.parent / "tune41/frames").glob("*.png")}
v = V.Vision()
rng = np.random.default_rng(7441)
counts = Counter()
for r in json.load(open(D.parent / "tune42/florr_train.json")):
    im = cv2.imread(r["file"])
    digest = key(im)
    if digest in excluded:
        continue
    excluded.add(digest)
    V.guard()
    h, w = im.shape[:2]
    scale = rng.uniform(0.68, 1.31)
    offset = (1 - scale) * np.array([w, h]) * 0.5 + rng.uniform(
        -0.135, 0.135, size=2
    ) * [w, h]
    bounds = np.array(r["box"]) * scale + np.tile(offset, 2)
    if np.any(bounds[:2] < 0) or np.any(bounds[2:] >= [w, h]):
        continue
    bounds = np.r_[np.ceil(bounds[:2]), np.floor(bounds[2:])].astype(int).tolist()
    image = cv2.warpAffine(
        im, np.c_[np.eye(2) * scale, offset], (w, h), borderMode=cv2.BORDER_REPLICATE
    )
    pt = rng.integers([0, 0], [w, h]).tolist()
    marked = image.copy()
    draw_cursor(marked, pt)
    f = v.features(image, marked)
    np.savez(
        dest / (digest + ".npz"),
        off=f[0],
        conf=f[1],
        z=f[2],
        meta=json.dumps([pt, r["label"], bounds]),
    )
    counts[r["label"]] += 1
print(counts)
