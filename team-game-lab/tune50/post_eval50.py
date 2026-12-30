"""Fresh natural reconnect and post-fit observations. Replay probes do not dispatch actions."""

from collections import Counter
import os
import cv2
import numpy as np
from pathlib import Path
from records49 import read
from score49 import save
from context50 import PanelMatcher
from vision49 import regions, describe
from learn50 import labels
import florr_status
import report50

X = Path(os.environ["X"])
P = X / "post"


def align(events):
    groups = {}
    current = None
    for event in events:
        if event["op"] == "battle":
            current = event
            phase = event["phase"]
            row = groups.setdefault(
                phase,
                dict(
                    group=phase,
                    decisions=0,
                    advised=0,
                    attacked=0,
                    unrequested=0,
                    defended=0,
                    peak_gib=0,
                ),
            )
            row["decisions"] += 1
            asked = event["goal"].get("intent") == "fight"
            row["advised"] += int(asked)
        elif current and event["op"] == "radial":
            row["peak_gib"] = max(row["peak_gib"], event["peak"] or 0)
        elif current and event["op"] == "send":
            k = current["role"]
            if not event["receipts"].get(k, {}).get("sent"):
                continue
            keys = {key for step in event["actions"][k]["keys"] for key in step}
            attack = bool(keys & {"LB", "Space"})
            row["attacked"] += int(attack)
            row["unrequested"] += int(attack and not asked)
            row["defended"] += int(bool(keys & {"RB", "Shift"}))
        elif event["op"] == "acted":
            current = None
    return list(groups.values())


def main():
    report50.X = P
    events = read(P / "events.jsonl")
    save(X / "post_alignment.csv", align(events))
    times = list(report50.summarize())
    save(X / "post_windows.csv", times)
    print(times)
    pre = []
    for e in events:
        if e["op"] == "battle":
            break
        if e["op"] == "frame":
            p = P / "frames" / e["file"]
            state = florr_status.classify(str(p))
            if not pre or pre[-1][0] != state:
                pre.append((state, e["t"]))
    print("states", [(k, round(t - events[0]["t"], 1)) for k, t in pre])
    goals = [e["plan"] for e in events if e["op"] == "guide50"]
    print(
        "goals",
        Counter(g["intent"] for g in goals),
        sum(g["target"] == "无" and g["intent"] == "fight" for g in goals),
    )
    model = PanelMatcher(X)
    terms = sorted(set(model.labels))
    out = []
    for op in ("battle", "unseenBag"):
        counts = dict(
            frames=0, available=0, correct=0, miss=0, wrong=0, absent=0, false_move=0
        )
        for e in events:
            if e["op"] != op:
                continue
            path = P / "frames" / e["file"]
            names = labels(path) if op == "unseenBag" else []
            if op == "unseenBag" and not names:
                raise ValueError("no annotation")
            truth = {n: (x, y, r) for n, x, y, r in names}
            im = cv2.imread(str(path))
            boxes = regions(im)
            xy, rgb, _ = describe(im, np.empty((0, 3), "f"), boxes=boxes)
            pts = model.locate(im, boxes, xy, rgb, terms)
            counts["frames"] += 1
            for n, p in pts.items():
                if n not in truth:
                    counts["absent"] += 1
                    counts["false_move"] += int(p is not None)
                else:
                    counts["available"] += 1
                    x, y, r = truth[n]
                    if p is None:
                        counts["miss"] += 1
                    elif np.max(abs(np.array(p) - [x, y])) < r:
                        counts["correct"] += 1
                    else:
                        counts["wrong"] += 1
        if counts["frames"]:
            out.append(dict(group=op, **counts))
    print(out)
    save(X / "post_inventory.csv", out)


if __name__ == "__main__":
    main()
