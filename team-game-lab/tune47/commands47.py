"""Offline commander paraphrases on archived control tasks, with original gesture labels."""

from live47 import T, TAG, route38, check, digest
from run44 import save, parse_action, model
from learn44 import Candidate
import os, json, numpy as np, cv2
from collections import Counter
from pathlib import Path

src = json.loads((Path(os.environ["REWARD_LAB"]) / "manifest.json").read_text())
out = T / "commands"
out.mkdir()
seen = Counter()
m = model()
a = Candidate(m, [TAG, "replay44-47-j48", "replay44-47-s48"])
for i, r in enumerate(src):
    if r["group"] != "instruction" or r["split"] != "train":
        continue
    k = r["goal"]
    if seen[k] >= 2:
        continue
    check()
    f = Path(r["frame"])
    im = cv2.imread(str(f))
    rule = (
        "你是游戏操作指挥官。任务是演示一次指定控制方式，按要求把动作改写成另一句很短的游戏指令。准确保留按键名称、方向和点击或持续按住的区别，忽略背景画面中其他目标。不要移动鼠标或给坐标，只写一句指令。任务："
        + k
    )
    q = route38.ask(
        cv2.imencode(".png", cv2.resize(im, (640, 360)))[1].tobytes(), rule, 26
    )
    p = q["answer"].strip()
    if not p or len(p) > 35:
        continue
    z = m.vision.features(im, im)
    acts = {tag: parse_action(raw) for tag, raw in a.decode(*z, p).items()}
    target = parse_action(r["action"])
    np.savez(out / f"{i}.npz", off=z[0], conf=z[1], z=z[2])
    save(
        out / "events.jsonl",
        dict(
            i=i,
            sha=digest(f),
            frame=str(f),
            game=r["game"],
            planner=route38.MODEL,
            instruction=rule,
            requested=k,
            goal=p,
            plan_s=q["seconds"],
            target=target,
            action=acts[TAG],
            predictions=acts,
            source="command_replay",
        ),
    )
    print(i, k, p, flush=True)
    seen[k] += 1
