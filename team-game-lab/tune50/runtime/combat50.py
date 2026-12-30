"""Experimental, symmetric camera-relative inference for a cursor-steered character."""

import cv2
import math
import florr_actor
import florr_growth
import team_live
import team_vision
import team_runtime
from trial50 import record, decide_field, settings
from growth50 import digest


def vectors(height):
    step = min(1024, round(0.24 * height))
    return [[0, 0]] + [
        [
            round(step * math.cos((j + 0.5) * math.pi / 8)),
            round(step * math.sin((j + 0.5) * math.pi / 8)),
        ]
        for j in range(16)
    ]


def relative(action, shape, cursor):
    mouse = action["mouse"]
    if not (mouse["dx"] or mouse["dy"]):
        return action
    h, w = shape[:2]
    return dict(
        action,
        mouse=dict(
            mouse,
            dx=w // 2 + mouse["dx"] - cursor[0],
            dy=h // 2 + mouse["dy"] - cursor[1],
        ),
    )


def infer(k, view, image, pointer, role, stats, change):
    h, w = image.shape[:2]
    opts = vectors(h)
    repeat = stats.get("idle") or (change is not None and change < 0.025)
    goal = (
        role["text"]
        + "。你是画面中心角色，指针相对角色的方向控制移动。避免撞墙，寻找可通行的空地。根据画面自主决定移动方向、攻击、防御或等待。"
    )
    if repeat:
        goal += "上次行动未产生有效进展。请观察环境改用有效方向或动作。"
    boost = repeat and settings().get("phase") != "combat"
    request = dict(
        moves=opts[1:] if boost else opts,
        buttons=[None, "Space", "Shift", "LB"],
        uniform=True,
        retry=True,
        recheck=bool(repeat),
    )
    if settings().get("phase") in ("explore", "evidence", "engage"):
        from explore50 import reward_moves

        request["moves"] = reward_moves(opts[1:], change, stats, role.get("urgent"))
    if role.get("course") and not role.get("urgent"):
        from evidence50 import prefer

        request["moves"] = prefer(request["moves"], role["course"])
    if (
        settings().get("phase") == "engage"
        and role.get("intent") == "fight"
        and role.get("sighting")
        and not role.get("urgent")
    ):
        # Equal soft support for all four game stances. Do not select or inject a key.
        # The decoder can retain the idle prefix and emit no input.
        request["buttons"] = ["Space", "Shift", "LB", "RB"]
        goal += (
            "指挥官已描述目标。请核对实际距离和风险，自主决定使用攻击、防御或继续移动。"
        )
    result = team_runtime.infer(k, str(view), goal, steering=request)
    response = dict(result, actor_prompt=goal)
    cmd = team_vision.packet(result.get("action"))
    diag = result.get("diagnostics") or {}
    record(
        "radial",
        raw=cmd,
        change=change,
        selected=diag.get("selected"),
        peak=diag.get("peak"),
        retry=bool(repeat),
        urgent=role.get("urgent", False),
    )
    if cmd and [cmd["dx"], cmd["dy"]] in opts and diag.get("selected"):
        stats["_motion50"] = [cmd["dx"], cmd["dy"]]
        response["action"] = relative(result["action"], image.shape, pointer)
    return response


def turn(live, frames, states, capture, move, cfg):
    k, path = next(iter(frames.items()))
    obs = florr_growth.read(path)
    if obs.get("panel"):
        from equip50 import idle

        idle(live, cfg, "意外打开面板")
        return True
    im = cv2.imread(path)
    if cfg["phase"] in ("evidence", "engage"):
        from evidence50 import plan_goal

        role = plan_goal(live, k, path, im)
    elif cfg["phase"] == "explore":
        from explore50 import plan_goal

        role = plan_goal(live, k, path, im)
    else:
        role = decide_field(live, k, path, im)
    record(
        "battle",
        role=k,
        goal=role,
        main=obs.get("main"),
        risk=florr_actor.field_risk(im),
        xp=team_live.experience_width(im),
        file=digest(path),
    )
    live.plans += 1
    plan = dict(
        strategy="solo",
        guide=0,
        roles={k: role},
        brief="花园生存与采集",
        fieldController=True,
    )
    report = florr_actor.turn(live, frames, plan, capture, move)
    live.context.remember(report)
    record(
        "acted",
        role=k,
        feedback=live.feedback[k],
        stats={j: v for j, v in live.stats[k].items() if not j.startswith("_")},
    )
    return True
