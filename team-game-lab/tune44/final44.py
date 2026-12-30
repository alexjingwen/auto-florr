from learn44 import gesture
from balance44 import D, combined, rotate
import numpy as np
import learn44 as old
import json


def features_at(path):
    with np.load(path) as a:
        return a["off"], a["conf"], a["z"]


def recent():
    for folder in sorted([D / "mc10", D / "mc11"]):
        steps = list(map(json.loads, open(folder / "events.jsonl")))
        for j, r in enumerate(steps[:-1]):
            after = steps[j + 1]["after"]
            motion = any(b.get("look") for b in r["receipt"]["applied"])
            aim = not r["before"]["cursor"] and after["cursor"] and motion
            press = any(b.get("lb") == "press" for b in r["receipt"]["applied"])
            gained = sum(c for _, c in after["inventory"]) > sum(
                c for _, c in r["before"]["inventory"]
            )
            if not (aim or (press and gained)):
                continue
            f = features_at(folder / (str(r["i"]) + ".npz"))
            a = r["action"]
            goal = r["goal"]
            xy = [a["mouse"][u] for u in ["dx", "dy"]]
            if aim:
                yield *f, goal, xy, a["keys_33ms"], None, "pan"
            if press and gained:
                for p in [
                    goal,
                    "按住左键采集目标。",
                    "准星已经对准目标，可以采集。长按左键。",
                    "保持按住鼠标左键",
                    "持续长按左键采集。",
                ]:
                    yield *f, p, xy, a["keys_33ms"], None, "confirmed"


def replay():
    for e in combined():
        yield e
        if e[-1] in ("dock", "harbor", "held"):
            for p in ["把飞船送到港口", "按住飞船拖向港口"]:
                yield *e[:3], p, *e[4:]
    for file in sorted((D / "vary").glob("*.npz")):
        pt, word, box = json.loads(str(np.load(file)["meta"]))
        f = features_at(file)
        for label in ("开始", "继续", "确定"):
            found = label == word
            reg = dict(origin=pt, box=box, others=[]) if found else None
            for p in (f"请按「{label}」。没有同名按钮时不要操作。", f"点击「{label}」"):
                yield *f, p, [0, 0], gesture("LB" if found else ""), reg, "varied"
    for _ in range(4):
        yield from recent()


if __name__ == "__main__":
    old.train("replay", replay, rotate)
