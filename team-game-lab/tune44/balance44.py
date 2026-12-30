from refine44 import D, extra_examples
import numpy as np
from learn44 import gesture
import learn44 as old

camera = old.camera_examples


def rotate():
    for p, xy in camera():
        yield p, xy
        if p.startswith("向") and p.endswith("转动视角"):
            d = p[1]
            for suffix in [
                "调整视角",
                "转身",
                "转",
                "转头",
                "看一点",
                "移视角",
                "方转动镜头",
                "转视角",
                "转动视角寻找目标",
            ]:
                yield "向" + d + suffix, xy
            for prefix in ["视角向", "转向", "镜头朝", "视角往", "往"]:
                yield prefix + d, xy


def combined():
    rng = np.random.default_rng(744)
    views = []
    for path in sorted(D.glob("mc[1-6]/*.npz")):
        with np.load(path) as a:
            views.append((a["off"], a["conf"], a["z"]))
    for e in extra_examples(rotate):
        if e[-1] == "missing" and rng.random() < 0.66:
            continue
        yield e
        if e[-1] in ("pan", "hold", "pair", "instruction") and rng.random() < 0.64:
            yield *views[rng.integers(len(views))], *e[3:]
    for _ in range(3):
        for p, xy in rotate():
            yield (
                *views[rng.integers(len(views))],
                p,
                xy.tolist(),
                gesture(),
                None,
                "pan",
            )


if __name__ == "__main__":
    old.train("balance", combined, rotate)
