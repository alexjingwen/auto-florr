"""只对同帧、同任务、未派发的连续合法空包作有界重试。没有最优动作标签。"""

import json
import env37  # noqa: F401
from judge import decode

SUFFIXES = ("t070", "t100", "t115", "t135")
EXTRA = ["ref_heat", "rl_heat", "rl_vote", "rl_option", "rl_vision"]


def is_idle(action):
    return action is not None and not (
        any(action["keys"]) or action["dx"] or action["dy"] or action.get("wheel", 0)
    )


def recover(
    first,
    second,
    candidates,
    *,
    same_task,
    unchanged,
    sent,
    waiting,
    urgent,
    agree=False,
):
    if (
        waiting
        or urgent
        or sent
        or not same_task
        or not unchanged
        or not is_idle(decode(first))
        or not is_idle(decode(second))
    ):
        return second
    seen = {}
    for raw in candidates[:4]:
        out = decode(raw)
        if out is None or is_idle(out):
            continue
        if not agree:
            return raw
        key = json.dumps(out, sort_keys=True)
        if key in seen:
            return raw
        seen[key] = True
    return second


def proposed(raw, vision):
    def retry(prefix, candidates, agree=False):
        cold = raw[prefix + "_cold"]
        return recover(
            cold,
            cold,
            candidates,
            same_task=True,
            unchanged=True,
            sent=False,
            waiting=False,
            urgent=False,
            agree=agree,
        )

    def heat(prefix):
        return [raw[prefix + "_" + tag] for tag in SUFFIXES]

    options = [raw["sft"], raw["option"]]
    # 两个独立策略对非空间键鼠操作意见一致时才尝试。视觉目标只用单独的读字支路。
    if any((c := decode(x)) is None or c["dx"] or c["dy"] for x in options):
        options = []
    if vision is None:
        assist = retry("rl", options, True)
    else:
        assist = retry("rl", [vision])
    return dict(
        ref_heat=retry("ref", heat("ref")),
        rl_heat=retry("rl", heat("rl")),
        rl_vote=retry("rl", heat("rl"), True),
        rl_option=retry("rl", options, True),
        rl_vision=assist,
    )
