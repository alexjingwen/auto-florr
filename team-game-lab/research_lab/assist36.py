"""只在文字分类拒绝时调用本机转录器。没有页面访问权，绝不执行模型生成的按键。"""

import math

from color36 import color_boxes
from isolate36 import locate
from local36 import ask
from refine36 import innermost
from regions36 import PROMPT, parse, proposals, select, sheet


def fallback(cursor, raw, marked, goal, *, dense=False):
    x, y, p = locate(cursor, raw, marked)
    if not math.isfinite(x + y + p):
        return None, dict(reason="pointer_rejected")
    boxes = innermost(color_boxes(raw) or proposals(raw))
    if dense and not boxes:
        from clutter36 import cards

        boxes = cards(raw)
    if not boxes:
        return None, dict(reason="no_boxes")
    reply = ask(sheet(raw, boxes), PROMPT, limit=160)
    try:
        labels = parse(reply["answer"])
        point = select(boxes, labels, goal)
    except (ValueError, TypeError):
        return None, dict(reason="invalid_transcript")
    if point is None:
        return None, dict(reason="no_unique_match")
    return dict(
        act=True, dx=round(point[0] - x), dy=round(point[1] - y), drag=None
    ), dict(reason="transcribed")
