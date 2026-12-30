"""Evaluate paired Qwen and Lumine2, including tasks with a missing target."""

from live47 import T, TAG, check, save, route38, digest
from flower47 import policy
from run44 import parse_action, packet, is_idle, draw_cursor
import cv2, numpy as np, sys, json, time, shutil, os, threading, subprocess
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

sys.argv = ["games", "--confirm"]
import games as G

G.RUN = T / os.getenv("OUT", "team")
G.RUN.mkdir()
G.tags = [TAG]
G.plans = [
    dict(game=g, stage=j, seed=479011 + 17 * k, wait=j >= 18)
    for j in range(22)
    for k, g in enumerate(("forge", "fleet", "raid", "cabinet"))
]


def infer(i, start, word):
    check()
    f = G.RUN / f"{i}.png"
    shutil.copyfile(G.RUN / "view.png", f)
    im = cv2.imread(str(f))
    h, w = im.shape[:2]
    sm = cv2.resize(im, (1000, round(1000 * h / w)), interpolation=cv2.INTER_AREA)
    rule = f"你指挥游戏控制模型。当前任务是在图中单击文字完全等于「{word}」的游戏按钮。看图分辨相似按钮，只答一句包含按钮原文的简短中文点击指令。如果没有完全同名按钮，只回答等待。不写位置或编号，不解释。"
    for attempt in range(3):
        try:
            q = route38.ask(cv2.imencode(".png", sm)[1].tobytes(), rule, 25)
            p = q["answer"].strip()
            if p and len(p) < 28 and "\n" not in p:
                break
        except (TimeoutError, OSError):
            pass
    else:
        raise RuntimeError("No valid plan")
    marked = im.copy()
    draw_cursor(marked, start)
    t = time.monotonic()
    z = v.features(im, marked)
    act = parse_action(a.decode(*z, p)[TAG])
    elapsed = time.monotonic() - t
    cmd = packet(act)
    idle = is_idle(act)
    np.savez(f.with_suffix(".npz"), off=z[0], conf=z[1], z=z[2])
    save(
        G.RUN / "plans.jsonl",
        dict(
            i=i,
            frame=f.name,
            sha=digest(f),
            start=start,
            model=TAG,
            planner=route38.MODEL,
            instruction=rule,
            expected=word,
            goal=p,
            plan_s=q["seconds"],
            actor_s=elapsed,
            action=act,
            idle=idle,
        ),
    )
    print(i, word, p, idle, flush=True)
    return {
        TAG: dict(cmd=cmd, status="idle" if idle else "input" if cmd else "invalid")
    }


G.infer = infer
with ThreadPoolExecutor(1) as G.worker, (G.RUN / "events.jsonl").open("x") as G.events:
    a, v = G.worker.submit(policy).result()
    with G.ThreadingHTTPServer(("127.0.0.1", 0), G.Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cfg = dict(
            engine=(Path(os.environ["APP"]) / "ego/adaptive.mjs").as_uri(),
            frame=str(G.RUN / "view.png"),
            url="http://127.0.0.1:" + str(server.server_port) + G.token,
            plans=G.plans,
            tags=G.tags,
        )
        try:
            src = (
                (G.CODE / "sequence.mjs")
                .read_text()
                .replace("AutoPlay-Action43", "AutoPlay-47")
                .replace("(r.wait?1:2)", "1")
            )
            subprocess.run(
                ["ego-browser", "nodejs"],
                input="const cfg=" + json.dumps(cfg) + ";\n" + src,
                text=True,
                check=True,
            )
        finally:
            server.shutdown()
