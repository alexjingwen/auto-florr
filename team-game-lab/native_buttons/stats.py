from pathlib import Path
import json, collections
from statistics import median
import os

os.chdir(Path(__file__).parent)
history = list(map(json.loads, Path("history.jsonl").open()))
for tag in ("button", "mixed"):
    group = [r for r in history if r["stage"] == tag]
    if group:
        best = min(group, key=lambda r: r["metric"])
        print(tag, best["epoch"], best["training"], best["base"], best["validation"])
if Path("eval.jsonl").exists():
    rows = list(map(json.loads, Path("eval.jsonl").open()))
    assert len(set((r["tag"], r["id"]) for r in rows)) == len(rows)
    complete = {
        i for i, n in collections.Counter(r["id"] for r in rows).items() if n == 3
    }
    for group in ("original", "later", "absent"):
        for tag in ("base", "button", "mixed"):
            selection = [
                r
                for r in rows
                if r["group"] == group and r["tag"] == tag and r["id"] in complete
            ]
            if selection:
                print(
                    group,
                    tag,
                    len(selection),
                    dict(collections.Counter(r["result"] for r in selection)),
                    median(x["sec"] for x in selection),
                )
