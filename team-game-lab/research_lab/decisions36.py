"""模型输入为图片和目标词。只有推理完成后才装配场景，用于回放。"""

import json
import math
import os
import sys
import time

from lab36 import DATA, HERE, REWARD, ROOT, SOURCE, arena, guard, inputs

# 下列项目模块依赖 lab36 初始化的路径。
import button_actor
import cv2
import word_actor
from samples34 import packet

from query36 import goal_word
from regions36 import parse, select

CONFIDENCE = 0.77
TAGS = {
    "core": ["base", "r35_x05"],
    "reader": ["old", "new", "gated", "guarded"],
    "direct": ["whole", "hybrid"],
    "tiles": ["region"],
    "compact": ["small"],
}
OLD = ROOT / "training/buttons226/cursor.safetensors"


def model(f):
    m = button_actor.Cursor()
    m.load_weights(str(f))
    m.eval()
    return m


def cursor(im, m):
    x, y, p = button_actor.locate(m, im)
    if not all(math.isfinite(a) for a in (x, y, p)):
        raise ValueError("bad cursor")
    return x, y, p


def read(name):
    rows = [
        json.loads(line) for line in (DATA / (name + ".jsonl")).read_text().splitlines()
    ]
    result = {r["id"]: r for r in rows}
    if len(result) != len(rows):
        raise ValueError("duplicate")
    return result


def click(position, origin):
    if position is None or origin is None:
        return packet()
    dx, dy = (round(a - b) for a, b in zip(position, origin))
    return packet("LB", dx, dy)


def project(point, w, h):
    if point is None:
        return None
    if (
        not isinstance(point, list)
        or len(point) != 2
        or not all(type(a) in (float, int) and 0 <= a <= 1000 for a in point)
    ):
        raise ValueError("point format")
    return point[0] * w / 1000, point[1] * h / 1000


def decide(group):
    c = (
        read("native")
        if group == "core"
        else read("whole")
        if group == "direct"
        else read("region")
        if group == "tiles"
        else read("small")
        if group == "compact"
        else {}
    )
    if group != "core":
        current = model(HERE / "cursor36.safetensors")
    if group == "reader":
        old = model(OLD)
        reader = word_actor.load(
            SOURCE / "link32/glyph32.safetensors", expanded=True, wide=True
        )
    for uid, png, goal in inputs():
        word = goal_word(goal)
        if not word and group != "core":
            continue
        guard()
        start = time.monotonic()
        info = {}
        if group == "core":
            results = c[uid]["raw"]
        else:
            im = cv2.imread(str(png))
            h, w = im.shape[:2]
            x, y, p = cursor(im, current)
            origin = (x, y) if p >= CONFIDENCE else None
            info["confidence"] = p
            if group == "reader":
                from guard36 import locate

                a0, b0, _ = locate(current, im, 12.5)
                safe = (a0, b0) if math.isfinite(a0 + b0) else None
                oldx, oldy, _ = cursor(im, old)
                point = None
                if word in reader.words[:-1]:
                    prob, a, b = word_actor.locate(reader, im, [word])[word]
                    if prob >= 0.995:
                        point = (a, b)
                results = dict(
                    old=click(point, (oldx, oldy)),
                    new=click(point, (x, y)),
                    gated=click(point, origin),
                    guarded=click(point, safe),
                )
            else:
                r = c[uid]
                try:
                    obj = parse(r["answer"])
                    if group == "direct":
                        target = project(obj["button"], w, h)
                        pointer = project(obj["cursor"], w, h)
                        if target and not pointer:
                            raise ValueError("missing pointer")
                        results = dict(
                            whole=click(target, pointer), hybrid=click(target, origin)
                        )
                    else:
                        if not r["boxes"]:
                            raise ValueError("no proposals")
                        target = select(r["boxes"], obj, word)
                        results = {TAGS[group][0]: click(target, origin)}
                except (KeyError, ValueError, TypeError):
                    # 解析失败计为无效包，不能把它当作正确等待。
                    results = {t: "" for t in TAGS[group]}
        info["seconds"] = time.monotonic() - start
        for tag in TAGS[group]:
            yield dict(id=uid, tag=tag, raw=results[tag], **info)


def replay(group, check=False, *, custom=None):
    import replay34

    replay34.LAB = arena()
    replay34.HERE = DATA
    script = (REWARD / "replay.mjs").read_text()
    marker = "if (digest!==item.digest)"
    if script.count(marker) != 1:
        raise ValueError("unexpected replay driver")
    script = script.replace("const pixels =", "let pixels =").replace(
        "const digest=", "let digest="
    )
    script = (
        "cfg.frames="
        + json.dumps(str(DATA / "frames"))
        + ";\n"
        + script.replace(marker, (HERE / "exact36.mjs").read_text() + marker)
    )
    (DATA / "replay.mjs").write_text(script)
    all_cases = json.loads((DATA / "cases.json").read_text())
    rows = [s for s in all_cases if group == "core" or goal_word(s["scenario"]["goal"])]
    path = DATA / (group + ".jsonl")
    if not check:
        predictions = list(decide(group) if custom is None else custom)
        if [(r["id"], r["tag"]) for r in predictions] != [
            (s["id"], t) for s in rows for t in TAGS[group]
        ]:
            raise RuntimeError("model set")
        if path.exists():
            if [
                (r["id"], r["tag"], r["raw"])
                for r in map(json.loads, path.read_text().splitlines())
            ] != [(r["id"], r["tag"], r["raw"]) for r in predictions]:
                raise RuntimeError("changed predictions")
        else:
            path.write_text("".join(json.dumps(r) + "\n" for r in predictions))
    replay34.run(group, TAGS[group], check, rows)


if __name__ == "__main__":
    os.umask(0o077)
    for name in sys.argv[1:]:
        if name in TAGS:
            replay(name, "--check" in sys.argv)
