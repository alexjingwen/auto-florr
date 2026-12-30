"""只给经核验的任务设置偏好。收益不由有没有键盘输入决定。"""

import paths34  # noqa: F401  加载本机游戏动作协议路径
from lumine_protocol import parse_action
from hit_reward import click_reward

IDLE = "<|action_start|>0 0 0" + "<|action_sep|>" * 6 + "<|action_end|>"


def is_idle(action):
    return not any(action["mouse"].values()) and not any(action["keys_33ms"])


def single_click(action):
    keys = action["keys_33ms"]
    mouse = action["mouse"]
    if mouse["wheel"] or any(row not in ([], ["LB"]) for row in keys):
        return False
    down = [i for i, row in enumerate(keys) if row]
    # gameInput interprets a held button during movement as a drag.
    return (
        bool(down)
        and down[-1] - down[0] + 1 == len(down)
        and (len(down) == 1 or not (mouse["dx"] or mouse["dy"]))
    )


def reward(reference, attempt, *, region=None):
    """Use actual hit regions when available. Never infer a box from one demonstration."""
    if reference is None:
        return None
    target = parse_action(reference)
    try:
        actual = parse_action(attempt)
    except ValueError:
        return -2.0
    if region is not None and single_click(target):
        if is_idle(actual):
            return -1.0
        if not single_click(actual):
            return -1.5
        if region["box"] is None:
            raise ValueError("click demonstration has no target")
        x, y = region["origin"]
        m = actual["mouse"]
        return click_reward(
            (x + m["dx"], y + m["dy"]), region["box"], region.get("others", ())
        )
    if all(actual[key] == target[key] for key in ("mouse", "keys_33ms")):
        return 1.0
    if is_idle(actual) and not is_idle(target):
        return -1.0
    return -1.5


def decisions(tokens, empty, required):
    # 正确动作和空包有完全一致的前缀，首个分叉的隐藏状态对两者都有效。
    if required:
        for i, (target, other) in enumerate(zip(tokens, empty)):
            if target != other:
                if i == 0:
                    raise ValueError("action header mismatch")
                return [(i, other)]
        raise ValueError("missing action")
    if tokens != empty:
        raise ValueError("noncanonical wait")
    # 两个方向、滚轮和六个按键槽均须保持空。忽略协议尾部。
    return [(i, None) for i in [1, 3, 5, *range(7, 13)]]


def outcome(value, raw):
    if value == 1:
        return "ok"
    if value == -2:
        return "invalid"
    # A geometric miss can also score exactly -1.
    if value == -1 and is_idle(parse_action(raw)):
        return "idle"
    return "other"
