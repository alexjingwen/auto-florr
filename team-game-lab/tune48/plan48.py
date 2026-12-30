"""Read-only planner experiment. No browser, inventory mutation or action dispatch."""

import json
import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

# Earlier lab modules prepend a demo planner to sys.path. This audit uses the installed one.
sys.path.insert(0, os.environ["APP"])
import florr_growth as growth
import florr_guide
import route38
import team_plan as planner

T = Path(os.environ["T"])
fixtures = Path(os.environ["BASE"]) / "live/florr-tier/fixtures"
if not Path(planner.__file__).samefile(Path(os.environ["APP"]) / "team_plan.py"):
    raise RuntimeError(
        "Run the planning checks in a fresh interpreter with the installed AutoPlay app."
    )
original = planner.tier_choices


def pairs(data):
    return [
        (card["id"], i + 1)
        for card in data.get("bagCards", [])
        for i, slot in enumerate(data.get("main", []))
        if slot.split("-", 1)[-1] == card["name"]
        and 0 <= growth.tier(slot) < growth.tier(card)
    ]


def signature(data):
    return (
        tuple(data["main"]),
        tuple(sorted(c["id"] for c in data.get("bagCards", []))),
    )


def alternative(data, record, actions):
    out = original(data, record, actions)
    if not out or "wear" not in actions:
        return out
    out.pop("超过主栏最高品质的物品及可提升格", None)
    out["同名更高品质的可比较组合"] = pairs(data)
    out["建议"] = (
        "目标是整套装备的生存和有效输出。逐格比较换入、保留或留作材料的代价。优先比较同用途、同名的弱格，保留必要回复。若不换，说明具体理由。最高品质只是库存信息，不能代替逐格评估。不要猜测未见的属性。"
    )
    return out


def local(body):
    return planner.qwen.decode_plan(
        route38.local_plan(dict(body, temperature=0, seed=4801))
    )


def main():
    seen = set()
    with (T / "decisions.jsonl").open("w") as f:
        for path in sorted(fixtures.glob("*inventory*.png")):
            data = growth.read(path)
            s = signature(data)
            if s in seen:
                continue
            seen.add(s)
            key = path.name[0]
            for arm, fn in [("current", original), ("slots", alternative)]:
                with (
                    patch.object(planner, "tier_choices", fn),
                    patch.object(planner.qwen, "send_plan", local),
                ):
                    begin = time.monotonic()
                    result = planner.live_decision(
                        {key: path},
                        florr_guide.local_guide(),
                        {"observed": {key: data}, "recent": [], "progress": {}},
                    )
                r = result["roles"][key]
                options = pairs(data)
                same = r["task"] == "wear" and (r.get("item"), r.get("slot")) in options
                row = {
                    "case": path.name,
                    "arm": arm,
                    "pairs": options,
                    "task": r["task"],
                    "item": r.get("item"),
                    "slot": r.get("slot"),
                    "text": r["text"],
                    "same": same,
                    "basis": result.get("basis"),
                    "sec": round(time.monotonic() - begin, 3),
                    "kb": result.get("kbVersion"),
                }
                print(json.dumps(row, ensure_ascii=False), file=f, flush=True)
                print(path.name, arm, options, r["task"], r["text"], same, flush=True)


if __name__ == "__main__":
    main()
