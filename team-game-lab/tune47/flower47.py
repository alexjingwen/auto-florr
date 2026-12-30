"""One visual decision per shot. Only learned actions, no local target map."""

from live47 import T, TAG, check, digest, save, route38
from precision44 import Precision
from run44 import model, draw_cursor, parse_action, is_idle, packet
from learn44 import Candidate
import os, json, time, subprocess, sys, cv2, florr_status
from pathlib import Path

F = T / "florr"


def page(code):
    js = (
        'const t=await useTaskSpace("AutoPlay-47"),p=t.page("p1");if(new URL(await p.url()).origin!=="https://florr.io")throw Error("unexpected page");await p.snapshot();'
        + code
    )
    r = subprocess.run(
        ["ego-browser", "nodejs"], input=js, text=True, capture_output=True, timeout=25
    )
    if r.returncode:
        raise RuntimeError((r.stdout + r.stderr)[-460:])
    return "\n".join(
        x for x in (r.stdout + r.stderr).splitlines() if x.startswith('["')
    )


def snap(file):
    page("await p.screenshot({path:" + json.dumps(str(file)) + "})")
    return florr_status.classify(str(file))


def policy(tag=TAG):
    m = model()
    a = Candidate(m, [tag])
    v = Precision(m)
    assert digest(
        Path.home() / ".dsh/team-game/training/general44/policy.safetensors"
    ) == digest(Path(os.environ["D"]) / (TAG + ".safetensors"))
    return a, v


def infer(f, pt, a, v, hist):
    check()
    im = cv2.imread(str(f))
    h, w = im.shape[:2]
    sm = cv2.resize(im, (896, round(896 * h / w)), interpolation=cv2.INTER_AREA)
    q = route38.ask(
        cv2.imencode(".png", sm)[1].tobytes(),
        "你指挥游戏操作模型。目标是以游客方式进入并恢复游戏。只在普通断线、游客入口或游客大厅时，给出唯一所需按钮的简短中文点击指令，引用按钮文字，不给坐标。已经在场内、连接中、任何验证或需要登录账号或授权时只答 WAIT。不要选择账号、广告或购买。不要解释。上一步记录："
        + str(hist),
        35,
    )
    if os.getenv("BRIEF"):
        q = route38.ask(
            cv2.imencode(".png", sm)[1].tobytes(),
            "任务：以游客身份进入游戏，普通断线后恢复。游客游玩不需要登录。识别当前可用的游戏内按钮，直接给出下一步操作。用简短中文动词和按钮原文。禁止坐标、禁止解释。验证、账号登录、授权、广告、购买或已在游戏内只答 WAIT。",
            28,
        )
    p = q["answer"].strip()
    print("planner", p, flush=True)
    if not p or "WAIT" in p.upper() or len(p) > 40:
        return None
    marked = im.copy()
    draw_cursor(marked, pt)
    t = time.monotonic()
    features = v.features(im, marked)
    tag, raw = next(iter(a.decode(*features, p).items()))
    act = parse_action(raw)
    if os.getenv("WORD_HEAD"):
        from open47 import predict

        act = predict(f, pt, p)
        tag = "read47"

    r = dict(
        file=f.name,
        sha=digest(f),
        start=pt,
        goal=p,
        plan_s=q["seconds"],
        actor_s=time.monotonic() - t,
        action=act,
        idle=is_idle(act),
        cmd=packet(act),
        model=tag,
    )
    npz = f.with_suffix(".npz")
    import numpy as np

    np.savez(npz, off=features[0], conf=features[1], z=features[2])
    print("action", r["cmd"], flush=True)
    return r


def propose(label, tag):
    a, v = policy(tag)
    f = F / (label + ".png")
    state = snap(f)
    if state == "afk":
        print("verification")
        return
    im = cv2.imread(str(f))
    h, w = im.shape[:2]
    prior = (
        list(map(json.loads, open(F / "events.jsonl")))
        if (F / "events.jsonl").exists()
        else []
    )
    pt = prior[-1]["end"] if prior else [w // 2, h // 2]
    hist = [(r["goal"], r["idle"], r["after"]) for r in prior[-3:]]
    r = infer(f, pt, a, v, hist)
    if not r:
        return
    r["state"] = state
    c = r["cmd"]
    r["end"] = [pt[0] + c["dx"], pt[1] + c["dy"]]
    (F / (label + ".json")).write_text(json.dumps(r, ensure_ascii=False))
    if r["idle"]:
        save(F / "events.jsonl", dict(r, after=state, sent=False))


def dispatch(label):
    r = json.loads((F / (label + ".json")).read_text())
    assert not r["idle"]
    f = F / (label + "-before.png")
    state = snap(f)
    assert state != "afk" and (state == r["state"] or "unknown" in (state, r["state"]))
    im = cv2.imread(str(f))
    if cv2.absdiff(im, cv2.imread(str(F / r["file"]))).mean() > 12:
        raise RuntimeError("scene changed")
    end = r["end"]
    assert all(0 <= x < y for x, y in zip(end, im.shape[:2][::-1]))
    module = (Path(os.environ["APP"]) / "ego/adaptive.mjs").as_uri()
    js = (
        "const {gameInput}=await import("
        + json.dumps(module)
        + ");console.log(JSON.stringify(await gameInput(p,"
        + ",".join(map(json.dumps, [r["cmd"], r["start"], end]))
        + ")));"
    )
    result = page(js)
    print(result)
    time.sleep(1.0)
    after = snap(F / (label + "-after.png"))
    save(F / "events.jsonl", dict(r, sent=True, receipt=result, after=after))
    print("state", after)


if __name__ == "__main__":
    if sys.argv[1] == "apply":
        dispatch(sys.argv[2])
    else:
        propose(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else TAG)
