from records49 import read, T, root
from strategy49 import decide, semantic_options, command
import florr_growth as g
from pathlib import Path
import time
import json


def cases():
    for r in read(T / "manifest.jsonl"):
        if r["game"] == "inventory" and r["split"] == "test":
            yield "inventory", Path(r["path"]), {}
    for name in ["A-hud-081748", "B-hud-081748"]:
        p = root / "florr-tier/fixtures" / (name + ".png")
        yield "hud", p, {}
        yield "inspected", p, {"inspected": ["天赋", "背包", "合成"]}
        yield (
            "risk",
            p,
            {
                "danger": "受伤且威胁正在接近，需要马上脱离",
                "feedback": ["受击后生命继续下降"],
            },
        )
    for name in ["panelA", "afterA", "panelB", "afterB"]:
        yield "talents", root / "florr-fix/fixtures" / (name + ".png"), {}


def main():
    with (T / "plans.jsonl").open("x") as f:
        for kind, p, h in cases():
            data = g.read(p)
            t = time.monotonic()
            result = decide(p, data, h)
            pair = command(result)
            matches = semantic_options(data, h)[0].get("同名更高品质的可比较选项", [])
            row = dict(
                kind=kind,
                file=p.name,
                history=h,
                plan=result,
                pair=pair,
                seconds=time.monotonic() - t,
                same=any(tuple(a[:2]) == pair for a in matches),
                balance=data.get("points"),
            )
            print(json.dumps(row, ensure_ascii=False), file=f, flush=True)
            print(
                p.name,
                kind,
                result["intent"],
                pair,
                result.get("balance"),
                result.get("cost"),
                flush=True,
            )


if __name__ == "__main__":
    main()
