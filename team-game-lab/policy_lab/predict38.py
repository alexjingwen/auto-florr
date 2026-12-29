"""独立单帧诊断。只打印原生输入包，无权派发按键或直接操作游戏。"""

import argparse, json
from pathlib import Path
import cv2
from env38 import guard
from proposal38 import Proposer, quoted
from factor38 import structured, verified_text
from judge import decode
from recovery37 import is_idle


def predict(policy, im, goal, prefer_glyph=False):
    if im is None or im.ndim != 3 or im.shape[2] != 3 or not goal.strip():
        raise ValueError("需要当前彩色图像和非空任务")
    v = (
        verified_text(im, goal, policy)
        if quoted(goal)
        else structured(im, goal, policy)
    )
    raw = v["raw"]
    branch = v["branch"]
    if prefer_glyph and "glyph" in v:
        g = decode(v["glyph"])
        if g is not None and not is_idle(g):
            raw = v["glyph"]
            branch = "glyph"
    action = decode(raw)
    return dict(
        raw=raw,
        packet=action,
        source=branch,
        status="invalid"
        if action is None
        else "idle"
        if is_idle(action)
        else "candidate",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("goal")
    parser.add_argument("--prefer-glyph", action="store_true")
    args = parser.parse_args()
    guard()
    print(
        json.dumps(
            predict(
                Proposer(), cv2.imread(str(args.image)), args.goal, args.prefer_glyph
            ),
            ensure_ascii=False,
        )
    )
