"""No additional pair list in the prompt. Score same-name upgrades only after inference."""

import json
import os
import time
from unittest.mock import patch

from plan48 import (
    T,
    alternative,
    fixtures,
    florr_guide,
    growth,
    local,
    original,
    pairs,
    planner,
    signature,
)


def neutral(data, record, actions):
    out = original(data, record, actions)
    if not out or "wear" not in actions:
        return out
    out.pop("超过主栏最高品质的物品及可提升格", None)
    out["建议"] = (
        "目标是整套装备的生存和有效输出。按名字和用途逐格比较换入、保留或留作材料的代价。哪些同名弱格能直接升品？保留必要回复。最高品质不能代替逐格评估。看不清的数量、效果写未知。仅按已核实的当前库存决策，没有可论证的收益可以不换。"
    )
    return out


def run():
    extra = os.getenv("EXTRA_SLOTS") == "1"
    with (T / ("structured.jsonl" if extra else "blind.jsonl")).open("w") as f:
        for folder in (fixtures, fixtures.parent.parent / "florr-upgrade/fixtures"):
            if extra and folder == fixtures:
                continue
            seen = set()
            for path in sorted(folder.glob("*.png")):
                if folder == fixtures and "inventory" not in path.name:
                    continue
                if path.name[0] not in "AB":
                    continue
                data = growth.read(path)
                if (
                    data.get("panel") != "inventory"
                    or data.get("lesson")
                    or "wear" not in growth.options(data)
                ):
                    continue
                if signature(data) in seen:
                    continue
                seen.add(signature(data))
                key = path.name[0]
                for arm, fn in (
                    [("neutral", neutral)]
                    if folder == fixtures
                    else [("slots", alternative)]
                    if extra
                    else [("current", original), ("neutral", neutral)]
                ):
                    with (
                        patch.object(planner, "tier_choices", fn),
                        patch.object(planner.qwen, "send_plan", local),
                    ):
                        start = time.monotonic()
                        try:
                            result = planner.live_decision(
                                {key: path},
                                florr_guide.local_guide(),
                                {"observed": {key: data}, "recent": [], "progress": {}},
                            )
                        except (OSError, ValueError) as err:
                            print(
                                "error", arm, path.name, type(err).__name__, flush=True
                            )
                            result = {"roles": {key: {"task": "error"}}}
                    r = result["roles"][key]
                    choices = pairs(data)
                    same = (
                        r["task"] == "wear"
                        and (r.get("item"), r.get("slot")) in choices
                    )
                    row = {
                        "dataset": folder.parent.name,
                        "case": path.name,
                        "arm": arm,
                        "pairs": choices,
                        "task": r["task"],
                        "item": r.get("item"),
                        "slot": r.get("slot"),
                        "text": r.get("text"),
                        "same": same,
                        "basis": result.get("basis"),
                        "sec": round(time.monotonic() - start, 3),
                        "kb": result.get("kbVersion"),
                    }
                    print(json.dumps(row, ensure_ascii=False), file=f, flush=True)
                    print(
                        path.name,
                        arm,
                        len(choices),
                        r["task"],
                        r.get("text"),
                        same,
                        flush=True,
                    )


if __name__ == "__main__":
    run()
