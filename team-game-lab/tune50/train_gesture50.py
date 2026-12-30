"""Refit the existing head including zero-distance clicks and near-origin waits."""

from pathlib import Path
import numpy as np
import json
import os
from records49 import read, T, root
from fit49 import pilot_receipts
from policy49 import Motion, mx, nn, movement_input
from mlx.optimizers import AdamW

out = Path(os.environ["X"])


def main():
    rng = np.random.default_rng(5011)
    mx.random.seed(5011)
    cfg = json.loads((T / "v6/model.json").read_text())
    rows = read(root / "tune47/full_fit.jsonl") + list(pilot_receipts())
    vocab = cfg["keys"]
    x = []
    y = []
    for r in rows:
        k = r["evidence"]
        if not (
            r["game"] in ("pilot", "dock")
            and k in ("approach", "gain")
            or k in ("score", "wait")
        ):
            continue
        a = r["target"]
        dest = dict(
            approach="source", gain="destination", score="source", wait="origin"
        )[k]
        target = vocab.index(dict(endpoint=dest, keys=a["keys_33ms"]))
        for i in range(128 if k == "wait" else 32):
            d = np.hypot(a["mouse"]["dx"], a["mouse"]["dy"])
            both = [1, 1]
            single = k == "score"
            if k == "score" and i < 16:
                d = 0 if i < 4 else rng.uniform(0, 20)
            if k == "gain":
                d = rng.uniform(0, 5)
            if k == "approach" and i < 8:
                d = rng.uniform(12, 75)
            if k == "wait":
                both = [(0, 0), (0, 1), (1, 0)][i % 3]
                d = (
                    rng.uniform(0, 1200)
                    if i % 4 == 0
                    else rng.uniform(0, 20)
                    if i % 4 == 1
                    else 0
                )
                single = bool(rng.integers(2))
            x.append(movement_input(d, *both, single))
            y.append(target)
    gate = Motion(len(vocab))
    opt = AdamW(0.026)
    x, y = mx.array(np.array(x, "f")), mx.array(y)
    train = nn.value_and_grad(
        gate, lambda m: nn.losses.cross_entropy(m(x), y, reduction="mean")
    )
    for i in range(260):
        loss, g = train(gate)
        opt.update(gate, g)
        mx.eval(gate.parameters(), opt.state, loss)
    print(len(y), loss.item())
    gate.save_weights(str(out / "motion50.safetensors"))
    for mode in ("v6", "motion50"):
        gate.load_weights(
            str(
                T / "v6/motion.safetensors"
                if mode == "v6"
                else out / "motion50.safetensors"
            )
        )
        z = [
            movement_input(d, s, t, v)
            for s, t, v in [(1, 1, 1), (1, 1, 0), (0, 1, 0), (1, 0, 0)]
            for d in [0, 1, 3, 5, 20, 180, 780]
        ]
        print(
            mode,
            np.asarray(mx.argmax(gate(mx.array(z, mx.float32)), axis=1)).reshape(4, -1),
        )


if __name__ == "__main__":
    main()
