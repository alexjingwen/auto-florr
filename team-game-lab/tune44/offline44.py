from learn44 import Candidate, packs, click_reward
from learn44 import gesture
from run44 import D, parse_action, model, is_idle
import numpy as np
import json
import cv2
from florr_actor import draw_cursor
import sys
from collections import Counter
from collections import defaultdict


def evalset(m, other):
    for f, info in packs():
        source, q, xy, yes, g = info
        if source in ("challenge", "orbitwide", "postwide", "studio4", "harbor4"):
            p = f"选择「{q}」，没有该项时等待。"
            for tag, raw_action in (m.decode(*f, p) | other.decode(*f, p)).items():
                a = parse_action(raw_action)
                dist = np.linalg.norm(
                    np.array([a["mouse"][k] for k in ("dx", "dy")]) - xy
                )
                yield [
                    g,
                    tag,
                    "empty"
                    if is_idle(a) and yes
                    else "wait"
                    if is_idle(a)
                    else "misfire"
                    if not yes
                    else "same"
                    if a["keys_33ms"] == gesture("LB") and dist <= 8
                    else "other",
                ]


def histories(m, other):
    root = D.parent / "tune41"
    for i, (state, ref) in enumerate(json.load(open(root / "cases.json"))):
        im = cv2.imread(str(root / "frames" / f"{i}.png"))
        if ref:
            label, x, y, w, h = ref
        else:
            label = "确定"
        pt = np.random.default_rng(745 + i).integers([0, 0], [im.shape[1], im.shape[0]])
        marked = im.copy()
        draw_cursor(marked, pt)
        f = m.vision.features(im, marked)
        for yes in [True, False] if ref else [False]:
            word = label if yes else ("开始" if label == "确定" else "确定")
            p = "找到「" + word + "」并单击，缺失则不动。"
            for tag, raw_action in (m.decode(*f, p) | other.decode(*f, p)).items():
                a = parse_action(raw_action)
                u = pt + [a["mouse"][k] for k in ("dx", "dy")]
                ok = (
                    yes
                    and a["keys_33ms"] == gesture("LB")
                    and click_reward(u, [x, y, x + w - 1, y + h - 1]) == 1
                )
                yield [
                    state if yes else "absent",
                    tag,
                    "hit"
                    if ok
                    else "empty"
                    if is_idle(a) and yes
                    else "wait"
                    if is_idle(a)
                    else "misfire"
                    if not yes
                    else "other",
                ]


if __name__ == "__main__":
    m = model()
    other = Candidate(m, sys.argv[1:])
    for func in (evalset, histories):
        rows = defaultdict(Counter)
        for g, t, y in func(m, other):
            rows[(g, t)][y] += 1
        for k, v in sorted(rows.items()):
            print(k, dict(v))
