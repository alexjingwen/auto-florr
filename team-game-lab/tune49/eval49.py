import os
import json
import numpy as np
from pathlib import Path
from collections import defaultdict, Counter
from records49 import read, T
from policy49 import load_model, locate

folder = T / os.getenv("ARM", "v4")


def evalset(epoch, split):
    net, gate, meta = load_model(folder, epoch)
    report = defaultdict(Counter)
    detail = []
    for i, r in enumerate(read(T / "manifest.jsonl")):
        if r["split"] != split:
            continue
        with np.load(T / "tiles" / f"{i}-0.npz") as data:
            pts = locate(net, meta, data["xy"], data["rgb"], data["attr"])
        c = report[r["game"]]
        c["frames"] += 1
        check = {}
        for name, x, y, size in r["labels"]:
            p = pts.get(name)
            ok = p is not None and np.max(np.abs(np.array(p) - [x, y])) < size
            check[name] = bool(ok)
            c["labels"] += 1
            c["right"] += int(ok)
            c["missing"] += int(p is None)
        for src, dst in r["examples"]:
            c["pairs"] += 1
            c["both"] += int(check[src] and check[dst])
        if r["game"] == "inventory":
            detail.append(dict(name=Path(r["path"]).name, check=check, pts=pts))
    return dict(result=report, detail=detail)


if __name__ == "__main__":
    for e in [4, 8, 16, 24, 32]:
        if not (folder / f"match-{e}.safetensors").exists():
            continue
        v = evalset(e, "test")
        print(
            e,
            {
                k: (c["both"], c["pairs"], c["right"], c["labels"])
                for k, c in v["result"].items()
            },
        )
        (folder / f"eval-{e}.json").write_text(json.dumps(v, ensure_ascii=False))
        if e == 32:
            for d in v["detail"]:
                print(
                    d["name"],
                    [k for k, q in d["check"].items() if q],
                    {k: v for k, v in d["pts"].items() if "刺" in k or "主栏" in k},
                )
