"""只在本机回放历史图。标签限评分使用，不把预测发送给游戏。"""

import hashlib
import json
import os
import random
from collections import Counter

import cv2
from lab36 import ARTIFACTS, DATA, ROOT, SOURCE, guard

# 下列项目模块依赖 lab36 初始化的路径。
import florr_actor
import florr_status
import numpy as np
from judge import decode

import guard36
import isolate36
import quality36
import train_cursor36
from decisions36 import HERE, OLD, click, cursor, model, word_actor


def originals():
    lab = SOURCE / "link30"
    candidates = [lab / (f + ".png") for f in ("liveA", "liveB", "laterA")]
    candidates += sorted(SOURCE.glob("state-*.png"))
    for tag in ["actor-progress/florr", "actor-review"]:
        candidates += sorted((ROOT / "training" / tag).glob("*/after.png"))
    seen = set()
    for f in candidates:
        if not f.exists():
            continue
        state = florr_status.classify(str(f))
        if state not in ["offline", "lost"]:
            continue
        im = cv2.imread(str(f))
        digest = hashlib.sha256(im).digest()
        if digest in seen:
            continue
        box = florr_actor.named_control(im, "ack", state, "确定")
        if box:
            seen.add(digest)
            yield im, box, digest


def observed():
    seen = set()
    for f in sorted((ROOT / "training/actor-reconnect").glob("*/sample.json")):
        r = json.loads(f.read_text())
        e, sent = r["evidence"], r["receipt"]
        if not (
            r["objective"]["task"] == "ack"
            and e["kind"] == "transition"
            and e["state"] in ("lobby", "playing")
            and e["feedback"]["clicked"]
            and e["feedback"]["insideAfter"]
            and any("LB" in a for a in sent["keys"])
        ):
            continue
        before = f.with_name("actor.png")
        if (
            hashlib.sha256(before.read_bytes()).hexdigest() != r["before"]
            or hashlib.sha256(f.with_name("after.png").read_bytes()).hexdigest()
            != r["after"]
        ):
            raise ValueError("frame mismatch")
        if r["before"] in seen:
            continue
        seen.add(r["before"])
        marked = cv2.imread(str(before))
        box = florr_actor.visible_button(marked, "ack", "offline", "确定")
        if not box:
            raise ValueError("unscoreable")
        origin = [sent["cursor"][i] - sent[k] for i, k in enumerate(("dx", "dy"))]
        yield marked, box, origin, r["before"]


def run():
    old = model(OLD)
    new = model(HERE / "cursor36.safetensors")
    reader = word_actor.load(
        SOURCE / "link32/glyph32.safetensors", expanded=True, wide=True
    )
    stats = {}

    def evaluate(group, marked, raw, start, box):
        guard()

        def locate(im):
            p, x, y = word_actor.locate(reader, im, ["确定"])["确定"]
            return (x, y) if p >= 0.995 else None

        target = locate(marked)
        clear = locate(raw) if raw is not None else None
        a, b, _ = cursor(marked, old)
        x, y, _ = cursor(marked, new)
        u, v, _ = guard36.locate(new, marked, 12.5)
        safe = (u, v) if np.isfinite(u + v) else None
        actions = dict(
            old=click(target, (a, b)),
            new=click(target, (x, y)),
            guarded=click(target, safe),
        )
        qx, qy, _ = quality36.locate(new, marked)
        actions["stable"] = click(target, (qx, qy) if np.isfinite(qx + qy) else None)
        if raw is not None:
            actions["paired"] = click(clear, safe)
            ax, ay, _ = isolate36.locate(new, raw, marked)
            actions["isolated"] = click(
                clear, (ax, ay) if np.isfinite(ax + ay) else None
            )
        # 上述各分支均只见预测时可用的图像和文字。
        _, left, top, w, h = box
        for tag, out in actions.items():
            cmd = decode(out)
            if cmd is None:
                s = "invalid"
            elif not any(cmd["keys"]):
                s = "idle"
            elif (
                left <= start[0] + cmd["dx"] < left + w
                and top <= start[1] + cmd["dy"] < top + h
            ):
                s = "ok"
            else:
                s = "wrong"
            stats.setdefault(group, {}).setdefault(tag, Counter())[s] += 1

    cross = json.loads((ARTIFACTS / "round35/cross.json").read_text())
    selected = {r["original_sha256"] for r in cross if r["game"] == "florr"}
    for marked, box, pos, digest in observed():
        evaluate("observed", marked, None, pos, box)
        if digest in selected:
            evaluate("subset4", marked, None, pos, box)
    count = 0
    for im, box, digest in originals():
        count += 1
        h, w = im.shape[:2]
        rng = random.Random(b"independent36" + digest)
        for rep in range(2):
            pos = (rng.randrange(w), rng.randrange(h))
            for style in ("arrow", "reticle"):
                if style == "arrow":
                    marked = im.copy()
                    florr_actor.draw_cursor(marked, pos)
                else:
                    layers = cv2.split(im)
                    for ch in layers:
                        train_cursor36.draw(ch, *pos, style, random.Random(13), True)
                    marked = cv2.merge(layers)
                evaluate(style, marked, im, pos, box)
    print("backgrounds", count)
    stats["backgrounds"] = count
    print(json.dumps(stats))
    (DATA / "florr.json").write_text(json.dumps(stats, indent=2))


if __name__ == "__main__":
    os.umask(0o077)
    run()
