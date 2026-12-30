"""Diagnostic replay only. Arm B asks the planner for a supporting observation before a tactic."""

from pathlib import Path
import cv2
import json
import os
from records49 import read
from score49 import save

X = Path(os.environ["X"])
from evidence50 import ground


def main():
    records = read(X / "events.jsonl")
    examples = [r for r in records if r["op"] == "battle"]
    tests = {
        "evidence": [r for r in examples if r["phase"] == "evidence"][:4],
        "previous_fight": [
            r
            for r in examples
            if r["phase"] == "explore" and r["goal"].get("intent") == "fight"
        ][:8],
        "markers": [
            r for r in examples if r["phase"] == "baseline" and r["risk"].get("bars")
        ][:8],
    }
    rows = []
    with (X / "plancheck.jsonl").open("w") as f:
        for tag, cases in tests.items():
            n = miss = ambiguous = conflict = fight = escape = 0
            for r in cases:
                p = X / "frames" / r["file"]
                out = ground(cv2.imread(str(p)))
                print(
                    json.dumps(
                        dict(file=p.name, group=tag, output=out), ensure_ascii=False
                    ),
                    file=f,
                    flush=True,
                )
                n += 1
                miss += out["target"] == "无"
                ambiguous += "不确定" in out["target"]
                conflict += out["target"] == "无" and out["intent"] == "攻击"
                fight += out["intent"] == "攻击"
                escape += out["intent"] == "撤离"
            rows.append(
                dict(
                    group=tag,
                    n=n,
                    none=miss,
                    uncertain=ambiguous,
                    empty_fight=conflict,
                    fight=fight,
                    escape=escape,
                )
            )
    save(X / "plancheck.csv", rows)


if __name__ == "__main__":
    main()
