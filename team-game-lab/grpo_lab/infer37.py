"""比较同词表、同画面、同随机数的温度及 GRPO。独立保存首次输出，后续只读。"""

import hashlib
import json
import time
import numpy as np
from env37 import D, guard
from cases37 import inputs

TEMPS = [0.0, 0.70, 1.0, 1.15, 1.35, 1.6]
NAMES = ["cold", "t070", "t100", "t115", "t135", "t160"]
TAGS = [p + k for p in ("ref_", "rl_") for k in NAMES] + ["sft", "option"]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def generate():
    from native37 import Actor, mx
    from option37 import predict

    data = list(inputs())
    weights = [D / "grpo32.safetensors", D / "option_sft.npz", D / "option_grpo.npz"]
    spec = dict(
        temps=TEMPS,
        seed=375000,
        files={f.name: sha(f) for f in weights},
        inputs=sha(D / "inputs.json"),
        tags=TAGS,
    )
    lock = D / "evaluation.json"
    if lock.exists():
        if json.loads(lock.read_text()) != spec:
            raise ValueError("config changed")
    else:
        lock.write_text(json.dumps(spec))
    path = D / "predictions.jsonl"
    done = (
        [json.loads(line)["id"] for line in path.read_text().splitlines()]
        if path.exists()
        else []
    )
    assert done == [r[0] for r in data[: len(done)]]
    if len(done) == len(data):
        return
    actor = Actor()
    grpo, meta = mx.load(str(weights[0]), return_metadata=True)
    assert actor.vocab == json.loads(meta["vocab"])
    batch = len(TEMPS)
    for i, (uid, png, goal) in enumerate(data):
        if i < len(done):
            continue
        guard()
        start = time.monotonic()
        raw, _, features = actor.decode_group(
            png,
            goal,
            TEMPS * 2,
            375000 + i,
            [None] * batch + [grpo] * batch,
            paired=batch,
        )
        h = np.asarray(features)
        assert np.isfinite(h).all() and h.shape == (2, 4096)
        np.save(D / "frames" / (uid + ".npy"), h, allow_pickle=False)
        out = {**dict(zip(TAGS[: 2 * batch], raw, strict=True)), **predict(h)}
        assert set(out) == set(TAGS)
        s = dict(
            id=uid,
            raw=out,
            peak=round(mx.get_peak_memory() / 2**30, 3),
            sec=time.monotonic() - start,
        )
        with path.open("a") as f:
            print(json.dumps(s, ensure_ascii=False), file=f)
        print(i + 1, round(s["sec"], 3), s["peak"], flush=True)


if __name__ == "__main__":
    generate()
