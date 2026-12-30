"""Offline targets from input receipts or independently recognized inventory annotations."""

from records49 import read, T
from vision49 import describe
import cv2
import numpy as np


def load(r):
    return cv2.imread(r["path"]), np.load(T / "cache" / (r["sha"] + ".npy"))


def variant(im, prior, labels, scale, dx, dy):
    mat = np.array([[scale, 0, dx], [0, scale, dy]], "f")
    h, w = im.shape[:2]
    frame = cv2.warpAffine(im, mat, (w, h), borderMode=cv2.BORDER_REPLICATE)
    p = prior.copy()
    p[:, :2] = p[:, :2] * scale + [dx, dy]
    obj = [
        (name, x * scale + dx, y * scale + dy, d * scale) for name, x, y, d in labels
    ]
    return frame, p, obj


def main():
    data = read(T / "manifest.jsonl")
    out = T / "tiles"
    out.mkdir(exist_ok=True)
    stats = []
    rng = np.random.default_rng(491)
    for i, r in enumerate(data):
        im, p = load(r)
        labels = r["labels"]
        jobs = [(im, p, labels)]
        if r["game"] in ("inventory", "hud") and r["split"] == "fit":
            for _ in range(10 if r["game"] == "inventory" else 3):
                scale = rng.uniform(0.72, 1.08)
                dx = rng.uniform(-0.04, 0.21) * im.shape[1]
                dy = (
                    rng.uniform(-0.025, 0.94 - scale) * im.shape[0]
                    if scale < 0.96
                    else (0.98 - scale) * im.shape[0]
                )
                jobs.append(variant(im, p, labels, scale, dx, dy))
        for j, (im, p, targets) in enumerate(jobs):
            xy, rgb, attr = describe(im, p)
            target = []
            for name, x, y, radius in targets:
                d = np.linalg.norm(xy - [x, y], axis=1)
                if d.min() < radius:
                    if (
                        r["game"] in ("inventory", "hud")
                        and np.min(d[len(p) :], initial=np.inf) < radius
                    ):
                        d[: len(p)] = 1e8
                    target.append((name, int(np.argmin(d))))
            stats.append((r["game"], len(xy), len(target), len(targets)))
            np.savez(
                out / f"{i}-{j}.npz",
                xy=xy,
                rgb=rgb,
                attr=attr,
                names=np.array([k for k, _ in target]),
                ids=np.array([k for _, k in target]),
            )
    print(len(stats), max(a[1] for a in stats), sum(a[1] for a in stats))
    for k in sorted({a[0] for a in stats}):
        print(
            k,
            sum(a[2] for a in stats if a[0] == k),
            sum(a[3] for a in stats if a[0] == k),
        )


if __name__ == "__main__":
    main()
