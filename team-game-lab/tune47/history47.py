"""Call the real commander on historical frames. Use annotations only to score its actor."""

from live47 import T, TAG, check, save, route38
from flower47 import policy
from run44 import D, draw_cursor, parse_action, is_idle
from learn44 import click_reward, gesture
import cv2, numpy as np, json, hashlib

out = T / "history"
out.mkdir(exist_ok=True)


def digest(im):
    return hashlib.sha256(im.tobytes()).hexdigest()


seen = {digest(cv2.imread(str(p))) for p in (D.parent / "tune41/frames").glob("*.png")}
a, v = policy()
rng = np.random.default_rng(471)
for i, r in enumerate(json.load(open(D.parent / "tune42/florr_train.json"))):
    im = cv2.imread(r["file"])
    if im is None or digest(im) in seen:
        continue
    seen.add(digest(im))
    check()
    h, w = im.shape[:2]
    sm = cv2.resize(im, (896, round(896 * h / w)), interpolation=cv2.INTER_AREA)
    prompt = "你指挥游戏中的游客重新进场，辨认当前真实界面。普通断线、准备开始或结算界面只写一句短中文点击指令，引用唯一合适按钮的原文，不给位置或坐标。正在游玩、正在连接、需要登录或任何人工验证时只回答等待。不要解释。"
    try:
        q = route38.ask(cv2.imencode(".png", sm)[1].tobytes(), prompt, 32)
    except (TimeoutError, OSError) as exc:
        print(i, type(exc).__name__)
        continue
    p = q["answer"].strip()
    if not p or len(p) > 32:
        continue
    pt = rng.integers([0, 0], [w, h]).tolist()
    marked = im.copy()
    draw_cursor(marked, pt)
    f = v.features(im, marked)
    act = parse_action(a.decode(*f, p)[TAG])
    np.savez(out / f"{i}.npz", off=f[0], conf=f[1], z=f[2])
    end = np.array(pt) + [act["mouse"][u] for u in ["dx", "dy"]]
    reward = float(click_reward(end, r["box"]))
    ok = act["keys_33ms"] == gesture("LB") and reward == 1
    save(
        out / "events.jsonl",
        dict(
            i=i,
            frame=r["file"],
            sha=digest(im),
            model=TAG,
            planner=route38.MODEL,
            instruction=prompt,
            goal=p,
            plan_s=q["seconds"],
            action=act,
            start=pt,
            command_match=r["label"] in p,
            expected=r["label"],
            region=r["box"],
            idle=is_idle(act),
            reward=reward,
            hit=ok,
            source="historical_replay",
        ),
    )
    print(i, r["label"], p, ok, flush=True)
