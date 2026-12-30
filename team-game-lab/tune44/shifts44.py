from precision44 import Precision
from learn44 import Candidate, click_reward
from learn44 import gesture
from run44 import D, parse_action, model, is_idle
import visual43 as V
import numpy as np
import json
import cv2
from florr_actor import draw_cursor
import os
from collections import Counter
from collections import defaultdict


def test():
    m = model()
    tag = os.getenv("CANDIDATE", "balance44-22")
    other = Candidate(m, [tag])
    fine = Precision(m)
    root = D.parent / "tune41"
    logs = defaultdict(Counter)
    for i, (state, ref) in enumerate(json.load(open(root / "cases.json"))):
        orig = cv2.imread(str(root / "frames" / f"{i}.png"))
        rng = np.random.default_rng(int(os.getenv("TEST_SEED", "9541")) + i)
        for scale in map(float, os.getenv("SCALES", ".76,1.19").split(",")):
            V.guard()
            h, w = orig.shape[:2]
            offset = (
                (
                    rng.uniform(-0.075, 0.075, size=2) * [w, h]
                    + (1 - scale) * np.array([w, h]) * 0.5
                )
                if scale != 1
                else np.zeros(2)
            )
            mat = np.c_[np.eye(2) * scale, offset]
            im = cv2.warpAffine(orig, mat, (w, h), borderMode=cv2.BORDER_REPLICATE)
            point = rng.integers([0, 0], [w, h])
            if ref:
                word, x, y, bw, bh = ref
                bounds = np.r_[
                    np.ceil(scale * np.array([x, y]) + offset),
                    np.floor(scale * np.array([x + bw - 1, y + bh - 1]) + offset),
                ]
            else:
                word = "确定"
            marked = im.copy()
            draw_cursor(marked, point)
            f = m.vision.features(im, marked)
            g = fine.corrected(im, marked, f)
            for yes in [True, False] if ref else [False]:
                label = word if yes else ("开始" if word == "确定" else "确定")
                prompt = f"请按「{label}」。没有同名按钮时不要操作。"
                outputs = m.decode(*f, prompt) | other.decode(*f, prompt)
                outputs["precision44"] = other.decode(*g, prompt)[tag]
                for name, pred in outputs.items():
                    a = parse_action(pred)
                    end = point + [a["mouse"][k] for k in ("dx", "dy")]
                    ok = (
                        yes
                        and a["keys_33ms"] == gesture("LB")
                        and click_reward(end, bounds) == 1
                    )
                    logs[(scale, name)][
                        "hit"
                        if ok
                        else "empty"
                        if is_idle(a) and yes
                        else "wait"
                        if is_idle(a)
                        else "misfire"
                        if not yes
                        else "other"
                    ] += 1
    for k, n in logs.items():
        print(k, dict(n))


if __name__ == "__main__":
    test()
