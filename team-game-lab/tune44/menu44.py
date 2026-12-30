from run44 import D
import visual43 as V
import numpy as np
import cv2
import json
from florr_actor import draw_cursor
import hashlib


def digest(im):
    return hashlib.sha256(im.tobytes()).hexdigest()


dest = D / "menus"
dest.mkdir(exist_ok=True)
excluded = {
    digest(cv2.imread(str(p))) for p in (D.parent / "tune41/frames").glob("*.png")
}
v = V.Vision()
rng = np.random.default_rng(744)
for r in json.load(open(D.parent / "tune42/florr_train.json")):
    im = cv2.imread(r["file"])
    key = digest(im)
    if key in excluded:
        continue
    excluded.add(key)
    V.guard()
    pt = rng.integers([0, 0], [im.shape[1], im.shape[0]]).tolist()
    marked = im.copy()
    draw_cursor(marked, pt)
    f = v.features(im, marked)
    np.savez(
        dest / (key + ".npz"),
        off=f[0],
        conf=f[1],
        z=f[2],
        meta=json.dumps([pt, r["label"], r["box"]]),
    )
print("new", len(list(dest.glob("*.npz"))))
