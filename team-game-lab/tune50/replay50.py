"""Re-use immutable Lumine2 visual features. Compare both endpoints, gestures and absent-item motion."""

from collections import Counter, defaultdict
from pathlib import Path
import cv2
import numpy as np
import os
from records49 import read, T
from score49 import save
from policy49 import load_model, act
from geometry49 import ensemble, Prior
from vision49 import regions, describe
from context50 import PanelMatcher
from match50 import Matcher

X = Path(os.environ["X"])


def corpus(rows):
    for i, r in enumerate(rows):
        if r["split"] != "test":
            continue
        im = cv2.imread(r["path"])
        prior = np.load(T / "cache" / (r["sha"] + ".npy"))
        boxes = regions(im)
        feat = describe(im, prior, 0.16, boxes)
        alt = describe(im, prior, 0.30, boxes)[2]
        yield r["game"], r, im, boxes, feat, alt, 1, [0, 0], None
    test = {Path(r["path"]).name: r for r in rows if r["split"] == "test"}
    for e in read(T / "stress/events.jsonl"):
        r = test[e["file"]]
        im = cv2.imread(str(T / "stress" / f"{e['i']}.png"))
        prior = np.load(T / "stress" / f"{e['i']}.npy")
        boxes = regions(im)
        feat = describe(im, prior, 0.16, boxes)
        alt = describe(im, prior, 0.30, boxes)[2]
        yield (
            r["game"] + "_shift",
            r,
            im,
            boxes,
            feat,
            alt,
            e["scale"],
            e["offset"],
            e["pair"],
        )


def choose(cmd):
    return bool(cmd["dx"] or cmd["dy"] or any(cmd["keys"]))


def check(cmd, click):
    if click:
        return cmd["keys"] == [["LB"]] + [[]] * 5
    return cmd["keys"] == [["LB"]] * 6


def main():
    rows = read(T / "manifest.jsonl")
    vocab = {
        n
        for r in rows
        if r["game"] == "inventory" and r["split"] == "fit"
        for n, *_ in r["labels"]
        if not n.startswith("主栏")
    }
    net, gate, meta = load_model(T / "v6", 4)
    _, new, _ = load_model(T / "v6", 4)
    new.load_weights(str(X / "motion50.safetensors"))
    prior = Prior(T / "layout.npz")
    panel = PanelMatcher(X)
    ui = Matcher(X / "ui50.npz")
    scores = defaultdict(Counter)
    for game, r, im, boxes, feat, alt, scale, offset, requested in corpus(rows):
        pts = ensemble(net, meta, prior, feat, alt)
        truth = {
            n: (np.array([x, y]) * scale + offset, d * scale)
            for n, x, y, d in r["labels"]
        }
        start = list(map(int, im.shape[:2][::-1]))
        start = [x // 2 for x in start]
        for label, head in [("R49b", gate), ("R50", new)]:
            p = dict(pts)
            c = scores[label, game]
            c["frames"] += 1
            if label == "R50" and r["game"] in ("inventory", "hud"):
                xy, rgb = feat[0][-len(boxes) :], feat[1][-len(boxes) :]
                if r["game"] == "inventory":
                    p.update(
                        panel.locate(im, boxes, xy, rgb, sorted(set(panel.labels)))
                    )
                else:
                    for n in truth:
                        if n in ui.labels:
                            p[n] = ui.locate(xy, rgb, n)
            passed = {
                n: p.get(n) is not None and np.max(np.abs(p[n] - xy)) < d
                for n, (xy, d) in truth.items()
            }
            for s, d in r["examples"]:
                c["pairs"] += 1
                c["located"] += int(passed[s] and passed[d])
                cmd = act(head, meta, p, start, s, d)
                good = passed[s] and passed[d]
                if s == d:
                    good = good and check(cmd, True)
                elif good:
                    arrived = np.array(start) + [cmd["dx"], cmd["dy"]]
                    if not any(cmd["keys"]):
                        second = act(head, meta, p, arrived, s, d)
                        good = (
                            check(second, False)
                            and np.max(abs(arrived - truth[s][0])) < truth[s][1]
                            and np.max(
                                abs(
                                    arrived + [second["dx"], second["dy"]] - truth[d][0]
                                )
                            )
                            < truth[d][1]
                        )
                    else:
                        good = (
                            check(cmd, False)
                            and np.max(abs(start - truth[s][0])) < truth[s][1]
                            and np.max(abs(arrived - truth[d][0])) < truth[d][1]
                        )
                c["success"] += int(good)
                if [s, d] == requested:
                    c["designated"] += 1
                    c["requested_ok"] += int(good)
            if r["game"] == "inventory":
                for n in vocab - set(truth):
                    cmd = act(head, meta, p, [0, 0], n, "主栏第1格")
                    c["unavailable"] += 1
                    c["false_move"] += int(choose(cmd))
    keys = (
        "frames",
        "pairs",
        "located",
        "success",
        "designated",
        "requested_ok",
        "unavailable",
        "false_move",
    )
    save(
        X / "replay.csv",
        [
            dict(arm=arm, group=game, **{j: c[j] for j in keys})
            for (arm, game), c in sorted(scores.items())
        ],
    )


if __name__ == "__main__":
    main()
