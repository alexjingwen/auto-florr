"""Measure reachable endpoints, never feed target boxes to either model."""

import json
import os
from collections import Counter
from pathlib import Path

import cv2
import florr_growth as growth
import numpy as np
from florr_actor import draw_cursor
from learn44 import Candidate, V, features
from precision44 import Precision
from run44 import is_idle, model, parse_action

T = Path(os.environ["T"])
root = Path(os.environ["BASE"]) / "live/florr-tier/fixtures"
TAGS = [
    "replay44-46-16",
    "replay44-48-b64",
    "replay44-48-p64",
    "replay44-48-l24",
    "replay44-48-h24",
]


def within(p, box):
    x, y, w, h = box
    return bool(x <= p[0] < x + w and y <= p[1] < y + h)


def run():
    V.guard(True)
    m = model()
    actor = Candidate(m, TAGS)
    vision = Precision(m)
    rng = np.random.default_rng(4895)
    result = {tag: Counter() for tag in TAGS}
    with (T / "reach.jsonl").open("w") as f:
        for r in map(json.loads, (T / "decisions.jsonl").read_text().splitlines()):
            if r["arm"] != "slots" or r["task"] != "wear":
                continue
            path = root / r["case"]
            im = cv2.imread(str(path))
            goal = r["text"]
            h, w = im.shape[:2]
            for i in range(6):
                V.guard()
                start = rng.integers([0, 0], [w, h]).tolist()
                marked = im.copy()
                draw_cursor(marked, start)
                visual = vision.features(im, marked)
                actions = actor.decode(*visual, goal)
                offsets = features(*visual, goal, actor.pan)[-1]
                # Scoring only, after inference. Box denotes the recognized card interior.
                target = growth.select("wear", growth.read(path), r)["target"]["box"]
                endpoints = offsets + start
                for tag, raw in actions.items():
                    a = parse_action(raw)
                    end = np.array(start) + [a["mouse"][u] for u in ["dx", "dy"]]

                    def dist(p, target=target):
                        return np.linalg.norm(
                            p - (np.array(target[:2]) + np.array(target[2:]) * 0.5)
                        )

                    row = {
                        "trials": 1,
                        "available": int(any(within(p, target) for p in endpoints)),
                        "source": int(within(end, target)),
                        "start_in": int(within(start, target)),
                        "closer": int(dist(end) < dist(start)),
                        "idle": int(is_idle(a)),
                        "presses": int(any("LB" in sl for sl in a["keys_33ms"])),
                    }
                    result[tag].update(row)
                    print(
                        json.dumps(
                            dict(
                                **row, model=tag, start=start, action=a, case=r["case"]
                            )
                        ),
                        file=f,
                    )
    print(result)
    (T / "results/reach.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    run()
