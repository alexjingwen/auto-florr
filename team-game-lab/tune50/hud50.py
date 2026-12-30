"""Extend the retrieval bank for visually similar panel toggles using historical training crops."""

import os
import numpy as np
from pathlib import Path
from records49 import read, T
from match50 import Matcher
from vision49 import describe
import cv2

X = Path(os.environ["X"])
m = Matcher(X / "support-1.npz")
labels = []
chips = []
for i, r in enumerate(read(T / "manifest.jsonl")):
    if r["game"] == "hud" and r["split"] == "fit":
        with np.load(T / "tiles" / f"{i}-0.npz") as a:
            for n, j in zip(a["names"], a["ids"]):
                chips.append(a["rgb"][j])
                labels.append(n)
file = X / "ui50.npz"
np.savez(file, coef=m.coef, rgb=np.array(chips), labels=np.array(labels))
h = Matcher(file)
for r in read(X / "events.jsonl"):
    if r["op"] == "r49b" and r["pair"][0] == r["pair"][1]:
        p = X / "frames" / r["file"]
        im = cv2.imread(str(p))
        xy, rgb, _ = describe(im, np.empty((0, 3), "f"))
        print(r["pair"][0], r["file"][:7], h.locate(xy, rgb, r["pair"][0]))
