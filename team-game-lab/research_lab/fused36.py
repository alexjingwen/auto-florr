"""利用两种颜色表示补回漏检。首次成绩保留，修复后在同题上另行计数。"""

import json, math, os
from collections import Counter
import cv2
from lab36 import HERE, DATA, inputs, guard
from decisions36 import click, model, read, replay, TAGS
from regions36 import parse, select, PROMPT, sheet
from query36 import goal_word
from color36 import color_boxes
from local36 import ask
from quality36 import locate
from judge import score, decode


def more_boxes(boxes, colors):
    kept = list(boxes)
    for a, b, u, v in colors:
        if not any(
            abs(a + u / 2 - x - w / 2) < 0.3 * w
            and abs(b + v / 2 - y - h / 2) < 0.3 * h
            for x, y, w, h in kept
        ):
            kept.append([a, b, u, v])
    return kept


def predict():
    replies = read("region")
    net = model(HERE / "cursor36.safetensors")
    for uid, png, goal in inputs():
        word = goal_word(goal)
        if not word:
            continue
        guard()
        im = cv2.imread(str(png))
        r = replies[uid]
        boxes = more_boxes(r["boxes"], color_boxes(im))
        if not 0 < len(boxes) <= 16:
            yield dict(id=uid, tag="fused", raw="")
            continue
        if boxes != r["boxes"]:
            file = DATA / ("expanded-" + uid + ".json")
            if not file.exists():
                result = ask(sheet(im, boxes), PROMPT, limit=160)
                file.write_text(json.dumps(dict(**result, boxes=boxes)))
            r = json.loads(file.read_text())
            if r["boxes"] != boxes:
                raise ValueError("changed proposals")
        x, y, _ = locate(net, im)
        try:
            target = select(boxes, parse(r["answer"]), word)
            raw = click(target, (x, y) if math.isfinite(x + y) else None)
        except (ValueError, TypeError):
            raw = ""
        yield dict(id=uid, tag="fused", raw=raw)


def audit(directory=DATA):
    actions = {
        v["id"]: v
        for v in map(json.loads, (directory / "fused.jsonl").read_text().splitlines())
    }
    todo = [
        r
        for r in json.loads((directory / "cases.json").read_text())
        if goal_word(r["scenario"]["goal"])
    ]
    rows = [
        json.loads(line)
        for line in (directory / "fused-events.jsonl").read_text().splitlines()
    ]
    stats = {}
    for batch, s in zip(rows, todo, strict=True):
        (r,) = batch
        assert r["tag"] == "fused" and all(r[k] == v for k, v in s.items())
        assert decode(actions[r["id"]]["raw"]) == r["cmd"]
        stats.setdefault(s["scenario"]["scene"], Counter())[score(r, "native")] += 1
    print(stats)
    return stats


if __name__ == "__main__":
    os.umask(0o077)
    TAGS["fused"] = ["fused"]
    replay("fused", custom=predict())
    audit()
