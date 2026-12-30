"""Cross-check local proposals against an order-invariant whole-panel classifier."""

from pathlib import Path
import cv2
import numpy as np
import os
from context50 import panel_summary, PanelMatcher, context, support
from vision49 import regions, describe
from contextfit50 import examples
from learn50 import logistic, labels
from neighborfit50 import report
from records49 import read
from score49 import save

X = Path(os.environ["X"])
P = X / "post"


def stats(feat, boxes, model):
    values = support(boxes, feat, model.base, model.coef)
    return panel_summary(values)


def corpus():
    yield from examples()
    for e in read(P / "events.jsonl"):
        if e["op"] not in ("battle", "unseenBag"):
            continue
        p = P / "frames" / e["file"]
        yield e["op"], cv2.imread(str(p)), labels(p) if e["op"] == "unseenBag" else []


def main():
    model = PanelMatcher(X)
    terms = sorted(set(model.labels))
    train = []
    dev = []
    for tag, im, lab in corpus():
        boxes = regions(im)
        if not len(boxes):
            continue
        feat = context(im, boxes)
        s = stats(feat, boxes, model)
        if tag == "fit":
            train.append((s, bool(lab)))
            continue
        xy, rgb, _ = describe(im, np.empty((0, 3), "f"), boxes=boxes)
        logits = model.visual.predict(rgb, terms)
        logits[support(boxes, feat, model.base, model.coef) <= 0] = -1e6
        dev.append((tag, xy, {n: (x, y, r) for n, x, y, r in lab}, s, logits))
    x, y = map(np.asarray, zip(*train))
    coef = logistic(x, y, 1)
    np.save(X / "panel50.npy", coef)
    out = []
    for tag in sorted(set(r[0] for r in dev)):
        for mode in ("local", "pooled"):
            c = dict(
                frames=0,
                available=0,
                correct=0,
                miss=0,
                wrong=0,
                absent=0,
                false_move=0,
            )
            for batch, xy, truth, s, pred in dev:
                if tag != batch:
                    continue
                if mode == "pooled" and s @ coef[:-1] + coef[-1] <= 0:
                    pred = np.full_like(pred, -1e6)
                report(pred, terms, xy, truth, c)
            out.append(dict(mode=mode, group=tag, **c))
    save(X / "panel50.csv", out)


if __name__ == "__main__":
    main()
