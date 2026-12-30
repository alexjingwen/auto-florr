"""Model-directed survival trials, with pre/post observations and actual input receipts."""

import os, sys, time, json, hashlib, shutil
from pathlib import Path
import cv2, numpy as np
import team_runtime as R, team_vision as TV, mc_controller as M, route38
from mc44 import summarize
from context44 import surroundings
from run44 import save

T = Path(os.environ["T"])
TAG = "replay44-46-16"


def check():
    R.check_memory()
    if (T / "STOP").exists() or shutil.disk_usage(T).free < 95 * 2**30:
        raise RuntimeError("budget stop")


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def advice(im, s, prev):
    obs = {k: s[k] for k in ("health", "held", "safety", "cursor", "inventory")}
    obs.update(
        pitch=round(np.degrees(s["pitch"])),
        entities=surroundings(dict(blocks=s["entities"], yaw=s["yaw"])),
        recent=prev[-4:],
    )
    prompt = (
        "你指挥第一人称生存角色，安全采集并拾取自然掉落物，危险时先脱险，不能拆建筑或直挖脚下。cursor 是实际准星，无方块时左键空挥。徒手可挖泥土、草方块或原木，持按要等掉落后松手，拾取需靠近。wet为在水中。W前进，空格跳跃或上浮，转动视角不能位移。根据画面、实际按键和进展独立选择一步。操作没生效要调整方法，正常持续动作可以继续。只用一句短中文指令，写按键和按法或转动视角的方向，不写坐标，限十二字，不解释。"
        + json.dumps(obs, ensure_ascii=False)
    )
    if os.getenv("FEEDBACK"):
        prompt = (
            "你是生存游戏指挥官。安全优先，采集并拾取天然资源。请看图和最近操作回执，比较预期与实际效果。recent依次是目标、操作后准星、实际按键、移动距离、服务器回执、是否空包。look只代表转视角。没有执行预期动作时请换一种更直接的动词短语，只写单个动作本身，不带场景名、目标名或解释。危险时先脱险，水中空格可上浮，W前进。cursor为空则无法徒手挖掘，避免空挥。泥土和草方块要持续按住鼠标左键，掉落后松手靠近拾取。勿直挖脚下或拆建筑。分清按住、点按和松开。方向只用于视角，不给坐标。例：向下转动视角、按住W、长按鼠标左键、松开所有按键。请独立决定唯一下一步，最多八字。"
            + json.dumps(obs, ensure_ascii=False)
        )
    if os.getenv("STRATEGY"):
        prompt = (
            "你指挥第一人称生存角色。采集天然资源且背包数量确实增加才算完成。先避险，不拆建筑，不直挖脚下。cursor 是准星真实方块，null 时左键只会空挥。徒手挖石头不掉落，泥土、草方块、原木可获取。持续按住才会挖，挖掉后必须松开再按。掉落物 item 要靠近才入包，按住W前进，空格跳跃，水中优先上浮。entities给出附近物体的相对方位，pitch正数表示仰头。recent按顺序列出意图、后准星、实际按键、位移、回执、空包。请检查近几次操作是否与目标一致，持续无效果就换策略。第一行仅写当前状态和下一目标，第二行只写一个按键短语或向某方向转动视角，不写目标物体或坐标。例如：长按鼠标左键、松开所有按键、向右转动视角、按住W、按住W和空格。"
            + json.dumps(obs, ensure_ascii=False)
        )
        if os.getenv("STRATEGY") == "feedback3":
            prompt = (
                "目标为背包中获取自然资源。观察近几步是否只在调视角或在两个状态间来回切换，若无进展主动换策略。pitch、朝向角、位置、准星方块和背包用于判断实际效果。物体方位按角色朝向给出，前上表示在前方且高于脚面，跳上方块或越障可以按住W和空格。不要仅根据上下位置反复调视角。转动不能移动。禁止拆建筑或直挖脚下，危险时保命第一。"
                + prompt
            )
        if os.getenv("STRATEGY") == "progress":
            prompt = (
                "你指挥生存模式角色，优先保命，完整目标是让背包里多一种天然资源。禁止拆建筑或直挖脚下。徒手可获取泥土、草方块或原木，徒手挖石头不会掉落。cursor 是当前可触及的实际方块，null 时左键会空挥。长按鼠标左键可以挖掘，挖掉后松开，掉落物 item 要靠近才入包。entities 是相对角色方向，前上表示前方较高位置。水中先上浮。移动可按住 W，越障可按住W和空格。根据最近意图、实际回执与进展调整。注意look是转视角，不是移动。连续无效或两个动作来回抵消时请尝试不同的可行策略。不输出坐标或解释。只给一步简短中文指令，明确动作和具体按法，不同时做互相矛盾的事。"
                + json.dumps(obs, ensure_ascii=False)
            )
        if os.getenv("STRATEGY") == "cooperate":
            prompt = (
                "你是游戏指挥官。目标是安全采集并拾取天然资源。最重要的是提供执行模型能做的一步操作。它只看到当前画面和你的本次指令。最近反馈含目标、操作后准星、实际按键、位移、回执、空包和视角。实际没有输入时要换措辞。如果两条操作相互抵消，要换思路。移动指令包含键名与按法。转视角、移动、挖掘是不同意图，分步进行。每次只输出唯一动作，最多八字，不含位置、数字、物体名称或原因。"
                + "危险先脱险，跳跃或上浮用空格，W前进，越障可组合。禁止直挖脚下或拆建筑。cursor是准星当前方块，无目标左键为空挥；石头徒手不掉落，泥土草方块原木可获取，长按左键挖掘。掉落物 item 要靠近才入包。"
                + json.dumps(obs, ensure_ascii=False)
            )
        q = route38.ask(cv2.imencode(".png", im)[1].tobytes(), prompt, 66)
        q["instruction"] = prompt
        q["answer"] = (q["answer"].splitlines() or [""])[-1].strip()
        return q
    return route38.ask(cv2.imencode(".png", im)[1].tobytes(), prompt, 32)


def danger(s):
    return s["health"] < 16 or s["life"] or s["safety"]["enemy"]


def local_actor(tag):
    from run44 import model, draw_cursor, parse_action
    from learn44 import Candidate
    from precision44 import Precision
    import mlx.core as mx

    m = model()
    a = Candidate(m, [tag])
    v = Precision(m)

    def infer(file, goal):
        im = cv2.imread(str(file))
        marked = im.copy()
        draw_cursor(marked, [im.shape[1] // 2, im.shape[0] // 2])
        f = v.features(im, marked)
        np.savez(file.with_suffix(".npz"), off=f[0], conf=f[1], z=f[2])
        act = parse_action(a.decode(*f, goal)[tag])
        return dict(
            action=act,
            diagnostics=dict(
                reader=tag + "+local", peakGiB=mx.get_peak_memory() / 2**30
            ),
        )

    return infer


def play(out, n, player):
    from contextlib import nullcontext

    tag = os.getenv("CANDIDATE", TAG)
    local = local_actor(tag) if tag != TAG else None
    out.mkdir()
    version = digest(
        Path.home() / ".dsh/team-game/training/general44/policy.safetensors"
    )
    if local:
        version = digest(T / (tag + ".safetensors"))
    with nullcontext() if local else R.session(["A"], compact=True):
        assert local or R.action44_active("A")
        check()
        bot = M.start(username=player, survival=True)
        bot.continuous = True
        try:
            prev = []
            for i in range(n):
                check()
                t = time.monotonic()
                file = out / f"{i}.png"
                v = bot.render_view(file)
                s = summarize(v["state"])
                assert v["mode"] == "offscreen" and s["gameMode"] == "survival"
                if not i:
                    start = s["inventory"]
                    print("start", s)
                save(out / "snapshots.jsonl", s)
                if danger(s) or s["inventory"] != start:
                    print("end", s)
                    break
                q = advice(cv2.imread(str(file)), v["state"], prev)
                p = q["answer"].strip()
                if not p or len(p) > 40 or "\n" in p:
                    save(out / "planner_error.jsonl", dict(i=i, seconds=q["seconds"]))
                    break
                begin = time.monotonic()
                a = local(file, p) if local else R.infer("A", str(file), p)
                assert a["diagnostics"]["reader"] == tag + "+local" and a["action"]
                r = dict(
                    i=i,
                    at=time.time_ns(),
                    sha=digest(file),
                    model=version,
                    strategy=os.getenv("STRATEGY")
                    or os.getenv("FEEDBACK")
                    or "initial",
                    observation=surroundings(
                        dict(blocks=v["state"]["entities"], yaw=s["yaw"])
                    ),
                    planner=route38.MODEL,
                    instruction=q.get("instruction"),
                    goal=p,
                    plan_s=q["seconds"],
                    actor_s=time.monotonic() - begin,
                    action=a["action"],
                    diagnostics=a["diagnostics"],
                    idle=TV.confirmed_idle(a),
                    before=s,
                )
                risk = bot._request({"type": "risk"})["data"]
                if danger(risk):
                    save(out / "stop.jsonl", risk)
                    print("exit", risk)
                    break
                bot.apply(a["action"])
                b = summarize(bot._request({"type": "state"})["data"])
                r.update(
                    after=b, receipt=bot.last_input, elapsed_s=time.monotonic() - t
                )
                save(out / "events.jsonl", r)
                travel = round(
                    float(np.linalg.norm([s["pos"][k] - b["pos"][k] for k in "xyz"])), 2
                )
                prev.append(
                    [
                        p,
                        b["cursor"],
                        b["held"],
                        travel,
                        bot.last_input["applied"][:1],
                        r["idle"],
                        round(b["pitch"], 2),
                        round(b["yaw"], 2),
                    ]
                )
                print(
                    i,
                    p,
                    s["cursor"],
                    r["idle"],
                    bot.last_input["applied"],
                    b["cursor"],
                    b["health"],
                    b["inventory"],
                    round(r["elapsed_s"], 2),
                    flush=True,
                )
                if danger(b) or b["inventory"] != start:
                    break
        finally:
            bot.stop()


if __name__ == "__main__":
    play(T / sys.argv[1], int(sys.argv[2]), os.environ["MC_TEST_PLAYER"])
