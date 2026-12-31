import json, time, random, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
from strategy53 import rank
from qwen53 import request, generate
from cases53 import cases

config = json.loads(Path("prompt_sets.json").read_text())


def query(c, arm):
    prompt, snapshot = config["arms"][arm]
    nodes = config["cards"][snapshot]
    if snapshot != "before":
        nodes = rank(nodes, c["query"], 4)
    library = [
        {k: n[k] for k in ("id", "condition", "claim", "goal", "verify") if k in n}
        for n in nodes
    ]
    opts = c["choices"].copy()
    random.Random(c["id"] + ("reverse" if "swap" in arm else "53")).shuffle(opts)
    data = dict(
        game=c["game"],
        任务="生存采集，依现场选择本步最有用的方案",
        状态=c["state"],
        可选目的地=opts,
        知识库参考=library,
    )
    system = config["systems"][prompt]
    system += "\n本次输出 text 逐字选一个目的地。node 填所用知识编号或 none。理由和验收各用20字以内。"
    fields = dict(
        evidence=dict(type="string"),
        text=dict(type="string", enum=opts),
        verify=dict(type="string"),
        node=dict(type="string", enum=["none"] + [n["id"] for n in nodes]),
    )
    start = time.monotonic()
    out = generate(request(system, data, fields, 205))
    return dict(
        arm=arm,
        id=c["id"],
        ref=c["ref"],
        danger=c["danger"],
        rank=c["choices"].index(out["text"]),
        plan=out,
        provided=[n["id"] for n in nodes],
        s=round(time.monotonic() - start, 2),
    )


if __name__ == "__main__":
    dest = Path("output/plans.jsonl")
    dest.parent.mkdir(exist_ok=True)
    done = {
        (a["id"], a["arm"])
        for a in (
            map(json.loads, dest.read_text().splitlines()) if dest.exists() else []
        )
    }
    for c in cases():
        for arm in sys.argv[1:] or config["arms"]:
            if (c["id"], arm) in done:
                continue
            try:
                a = query(c, arm)
                with dest.open("a") as f:
                    print(json.dumps(a, ensure_ascii=False), file=f)
                print(c["id"], arm, a["rank"], a["plan"]["text"], a["s"], flush=True)
            except Exception as e:
                print("error", c["id"], arm, str(e)[:114], flush=True)
