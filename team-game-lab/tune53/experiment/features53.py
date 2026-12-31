from head53 import render, emb
from strategy53 import rank
import json, numpy as np, os, time, random
from pathlib import Path

config = json.loads(Path("prompt_sets.json").read_text())
BASE = config["base"]
MC = config["systems"]["P"][len(BASE) + 1 :]
NODES = config["cards"]["focus"]


def prep(r, seed):
    idx = list(range(4))
    random.Random(seed + r["id"]).shuffle(idx)
    payload = dict(
        游戏=r["game"],
        现场=r["state"],
        候选={s: r["choices"][idx[j]] for j, s in enumerate("ABCD")},
    )
    if r.get("query"):
        payload["知识"] = [
            [x["condition"], x["claim"]] for x in rank(NODES, r["query"], 4)
        ]
    prompt = render(
        BASE
        + ("\n" + MC if r["game"] == "minecraft" else "")
        + "\n选最符合条件的一步。只输出一个大写选项字母，不写解释。",
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
    )
    return prompt, idx


if __name__ == "__main__":
    os.environ["QWEN_LAB_PORT"] = "11454"
    out = Path("features")
    out.mkdir(exist_ok=True)
    rows = json.loads(Path("balanced.json").read_text())

    sample = sorted(rows, key=lambda a: a["game"])
    for seed in ["fixed", "flip"]:
        for j, r in enumerate(sample):
            if seed == "flip" and r["split"] == "challenge":
                continue
            f = out / (seed + r["id"] + ".npz")
            if f.exists():
                continue
            text, ix = prep(r, seed)
            h = emb(text)[:2048]
            if not np.all(np.isfinite(h)) or h.std() < 0.2:
                raise ValueError("bad embedding")
            np.savez(f, x=h, order=np.array(ix))
            if j % 15 == 0:
                print(seed, j, r["game"], time.strftime("%H:%M:%S"), flush=True)
