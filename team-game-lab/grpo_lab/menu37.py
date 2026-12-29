"""单帧视觉对照只接收目标词和画面。不加载语言模型。"""

import re
import json
import math
from env37 import SOURCE, D, guard
from cases37 import inputs
import cv2
from decisions36 import model, word_actor, click
from quality36 import locate


def predictions(rows):
    net = model(SOURCE / "research36/cursor36.safetensors")
    reader = word_actor.load(
        SOURCE / "link32/glyph32.safetensors", expanded=True, wide=True
    )
    records = {}
    for uid, png, goal in rows:
        word = re.search("「([^」]+)」", goal)
        if not word:
            continue
        guard()
        im = cv2.imread(str(png))
        label = word.group(1)
        p, x, y = word_actor.locate(reader, im, [label])[label]
        u, v, _ = locate(net, im)
        records[uid] = click(
            (x, y) if p >= 0.995 else None, (u, v) if math.isfinite(u + v) else None
        )
    return records


def run():
    records = predictions(inputs())
    (D / "menu.json").write_text(json.dumps(records))
    print(len(records))


if __name__ == "__main__":
    run()
