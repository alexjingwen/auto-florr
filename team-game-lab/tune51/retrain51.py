"""Fit an appearance head only on pre-change observations and R50 fit samples."""

import os
from pathlib import Path
import cv2
import numpy as np
from recent import get
from score49 import save
from context50 import PanelMatcher, context, support, panel_summary
from neighborfit50 import report
from vision49 import regions, describe
from learn50 import logistic, labels
from match50 import features
from contextfit50 import examples
from collections import defaultdict

folder = Path(os.environ["Y"])
base = PanelMatcher(Path(os.environ["X"]), pooled=True)
terms = sorted(set(base.labels))


def records():
    for stage, im, lab in examples():
        yield stage, im, lab, False
    after = False
    used = set()
    for e in get(folder / "events.jsonl"):
        if e["op"] == "equipped" and e["status"] == "confirmed":
            after = True
        if e["op"] not in ["build", "equipped", "navigated", "battle", "r49b"]:
            continue
        p = folder / "frames" / e["file"]
        if p in used or not p.is_file():
            continue
        used.add(p)
        if e["op"] == "battle":
            yield "combat51", cv2.imread(str(p)), [], False
        else:
            lab = labels(p)
            if not lab:
                continue
            yield "changed51" if after else "fit", cv2.imread(str(p)), lab, True


def run():
    tr = []
    dev = []
    for tag, im, lab, extra in records():
        boxes = regions(im)
        if not len(boxes):
            continue
        xy, rgb, _ = describe(im, np.empty((0, 3), "f"), boxes=boxes)
        c = support(boxes, context(im, boxes), base.base, base.coef)
        if tag == "fit":
            truth = np.full(len(xy), "", dtype="<U64")
            for n, x, y, d in lab:
                if n in terms:
                    truth[np.max(abs(xy - [x, y]), axis=1) < d] = n
            tr.append((rgb, truth, extra))
        else:
            present = panel_summary(c) @ base.panel[:-1] + base.panel[-1] > 0
            dev.append(
                (tag, xy, rgb, {n: (x, y, d) for n, x, y, d in lab}, (c > 0) & present)
            )
    ref = base.visual.samples
    classes = base.visual.labels
    print(
        "fit frames",
        len(tr),
        "r51",
        sum(r[-1] for r in tr),
        "eval",
        len(dev),
        flush=True,
    )
    coef = {"r50": base.visual.coef}
    pos = []
    neg = []
    for rgb, truth, _ in tr:
        z = features(rgb, ref)
        same = truth[:, None] == classes[None]
        pos.append(z[same])
        other = z[~same]
        neg.append(other[np.argsort(other[:, 2])[: min(len(other), 300)]])
    pos = np.concatenate(pos)
    neg = np.concatenate(neg)
    print("positive pairs", len(pos), "hard negatives", len(neg), flush=True)
    z = np.concatenate((pos, neg))
    target = np.arange(len(z)) < len(pos)
    for weight in (0.25, 1, 3, 10):
        coef[str(weight)] = logistic(z, target, weight)
        np.savez_compressed(
            folder / f"candidate-{weight}.npz",
            coef=coef[str(weight)],
            rgb=ref,
            labels=classes,
        )
    from robust51 import fit

    occlusion = fit(ref, classes, tr)
    for blend in (0.1, 0.25, 0.5, 0.75):
        value = coef["r50"] * (1 - blend) + blend * occlusion
        coef[f"mix{blend}"] = value
        np.savez_compressed(
            folder / f"candidate-mix{blend}.npz", coef=value, rgb=ref, labels=classes
        )
    from robust51 import monotone

    for wp in (0.5, 2, 6):
        b = monotone(z, target, wp)
        coef[f"mono{wp}"] = b
        np.savez_compressed(
            folder / f"candidate-mono{wp}.npz", coef=b, rgb=ref, labels=classes
        )
    stats = defaultdict(
        lambda: dict(
            frames=0, available=0, correct=0, miss=0, wrong=0, absent=0, false_move=0
        )
    )
    for tag, xy, rgb, truth, mask in dev:
        z = features(rgb, ref)
        for key, b in coef.items():
            raw = z @ b[:-1] + b[-1]
            score = np.column_stack([raw[:, classes == n].max(1) for n in terms])
            score[score < raw.max(1, keepdims=True) - 1e-6] = -1e6
            score[~mask] = -1e6
            report(score, terms, xy, truth, stats[tag, key])
    save(
        folder / "transfer.csv",
        [dict(group=t, weight=w, **s) for (t, w), s in stats.items()],
    )


if __name__ == "__main__":
    run()
