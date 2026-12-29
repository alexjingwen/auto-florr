"""只给模型图片和词，不给任何起点、终点、框或场景类别。"""

import json
import os
import re
import sys

from lab36 import DATA, guard, inputs
from local36 import MODEL, cv2, whole


def goal_word(goal):
    m = re.search(r"按钮「([^」]+)」", goal)
    return m.group(1) if m else None


def run(tag):
    if tag == "region":
        from regions36 import verify
    f = DATA / (tag + ".jsonl")
    done = (
        {r["id"] for r in map(json.loads, f.read_text().splitlines())}
        if f.exists()
        else set()
    )
    for i, (uid, png, goal) in enumerate(inputs()):
        word = goal_word(goal)
        if uid in done or not word:
            continue
        guard()
        im = cv2.imread(str(png))
        # 同一轮最多一个请求，失败不计入无目标。
        result = whole(im, word) if tag == "whole" else verify(im, word)
        with f.open("a") as out:
            print(
                json.dumps(dict(id=uid, model=MODEL, **result), ensure_ascii=False),
                file=out,
            )
        print(i + 1, round(result["seconds"], 2), flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    assert sys.argv[1] in ("whole", "region")
    run(sys.argv[1])
