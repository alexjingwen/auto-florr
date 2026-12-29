"""对历史任务解除词表和开头约束，验证增量是否还能减少漏操作。"""

from pathlib import Path
import json
from env37 import ARTIFACTS, D, REFERENCE
from transfer37 import TEMPS
from infer37 import sha


def run():
    from native37 import Actor, mx

    rows = json.loads((ARTIFACTS / "round35/cross.json").read_text())
    path = D / "full.jsonl"
    done = (
        [json.loads(line)["id"] for line in path.read_text().splitlines()]
        if path.exists()
        else []
    )
    assert done == [r["id"] for r in rows[: len(done)]]
    if len(done) == len(rows):
        return
    actor = Actor()
    params, meta = mx.load(str(D / "grpo32.safetensors"), return_metadata=True)
    assert actor.vocab == json.loads(meta["vocab"]) and meta["reference"] == REFERENCE
    for i, r in enumerate(rows):
        if i < len(done):
            continue
        png = Path(r["frame"])
        assert sha(png) == r["digest"]
        out, _ = actor.sample(
            png, r["goal"], TEMPS * 2, 379000 + i, paired_delta=(params, actor.sel)
        )
        n = len(TEMPS)
        item = dict(
            id=r["id"],
            ref=out[:n],
            rl=out[n:],
            peak=round(mx.get_peak_memory() / 2**30, 3),
        )
        with path.open("a") as f:
            print(json.dumps(item), file=f)
        print(i + 1, item["peak"], flush=True)


if __name__ == "__main__":
    run()
