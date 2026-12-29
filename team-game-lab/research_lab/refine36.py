"""只读最里层控件，避免将包含控件的说明面板当成单个按钮。"""

import json
import os
import random
from collections import Counter

from lab36 import DATA, HERE, guard

# 下列项目模块依赖 lab36 初始化的路径。
import florr_actor
from judge import decode

from color36 import color_boxes
from decisions36 import click, cursor, model
from florr36 import observed, originals
from local36 import ask
from regions36 import PROMPT, parse, select, sheet


def innermost(boxes):
    def parent(x, y, w, h):
        return any(
            x <= a
            and y <= b
            and a + s <= x + w
            and b + t <= y + h
            and s * t < w * h * 0.5
            for a, b, s, t in boxes
        )

    return [b for b in boxes if not parent(*b)]


def scenes():
    for m, box, start, digest in observed():
        yield "observed", m, m, box, start, digest
    for im, box, digest in originals():
        r = random.Random(b"paired36" + digest)
        h, w = im.shape[:2]
        start = (r.randrange(w), r.randrange(h))
        marked = im.copy()
        florr_actor.draw_cursor(marked, start)
        yield "paired", im, marked, box, start, digest.hex()


def rerun():
    net = model(HERE / "cursor36.safetensors")
    stats = {}
    for i, (group, im, marked, box, start, digest) in enumerate(scenes()):
        guard()
        dest = DATA / ("leaf-" + digest + ".json")
        boxes = innermost(color_boxes(im))
        if dest.exists():
            result = json.loads(dest.read_text())
            if result["boxes"] != [list(b) for b in boxes]:
                raise ValueError("box change")
        else:
            result = (
                dict(boxes=boxes, **ask(sheet(im, boxes), PROMPT))
                if boxes
                else dict(boxes=[], answer="{}", seconds=0.0)
            )
            dest.write_text(json.dumps(result, ensure_ascii=False))
        x, y, p = cursor(marked, net)
        # 只用文字判断。负例是同图形近词，同一帧上的两个指令分别计分。
        notes = []
        for word in ("确定", "确认"):
            try:
                labels = parse(result["answer"])
                target = select(boxes, labels, word)
                if not boxes:
                    raise ValueError("no proposals")
                cmd = decode(click(target, (x, y)))
            except (TypeError, ValueError):
                cmd = None
            _, u, v, w, h = box
            if cmd is None:
                reason = "invalid"
            elif not any(cmd["keys"]):
                reason = "idle" if word == "确定" else "wait"
            elif word == "确认":
                reason = "false"
            elif (
                u <= start[0] + cmd["dx"] < u + w and v <= start[1] + cmd["dy"] < v + h
            ):
                reason = "ok"
            else:
                reason = "miss"
            stats.setdefault(group + "-" + word, Counter())[reason] += 1
            notes.append(reason)
        print(i + 1, group, len(boxes), *notes, flush=True)
    (DATA / "refined.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2))
    print(stats)


if __name__ == "__main__":
    os.umask(0o077)
    rerun()
