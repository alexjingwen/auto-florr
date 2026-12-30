"""Detect malformed commander responses. Never select a key or click target."""

import re, time
from urllib.error import URLError


class PlanError(ValueError):
    pass


def valid(p):
    return bool(
        p
        and len(p) <= 25
        and not re.search(
            r"[\r\n]|<\||思考过程|<think>|\d|[一二三四五六七八九十]+[行列]", p, re.I
        )
    )


def request(call, style):
    elapsed = 0.0
    retries = []
    for n in range(3):
        hint = (
            style
            if n == 0
            else "只写简短动作和可见目标名称，不写推理、数字、坐标、行列或序号。"
            + ("只给动词和物体颜色或按键名。" if n == 2 else "")
        )
        started = time.monotonic()
        try:
            answer = call(hint)
        except (URLError, TimeoutError) as err:
            duration = time.monotonic() - started
            elapsed += duration
            retries.append(dict(error=type(err).__name__, seconds=duration))
            continue
        elapsed += answer["seconds"]
        p = answer["answer"].strip()
        if valid(p):
            return dict(answer=p, seconds=elapsed, retries=retries)
        retries.append(dict(length=len(p), seconds=answer["seconds"]))
    raise PlanError("invalid plan after three requests")
