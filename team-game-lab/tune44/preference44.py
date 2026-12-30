"""Small update using failed presses and successful acquisitions as pairwise evidence."""

from learn44 import Candidate, features, gesture, V
from run44 import model, D
from final44 import replay, recent
import numpy as np
import mlx.core as mx
import mlx.nn as nn
from mlx.optimizers import AdamW
import json


def failed():
    # Use only the first input in each failed hold, not subsequent repeats.
    for trial in (2, 9):
        folder = D / f"mc{trial}"
        for r in map(json.loads, (folder / "events.jsonl").read_text().splitlines()):
            if not any(a.get("lb") == "swing" for a in r["receipt"]["applied"]):
                continue
            if r["after"]["inventory"] != r["before"]["inventory"]:
                continue
            with np.load(folder / f"{r['i']}.npz") as f:
                for phrase in [
                    r["goal"],
                    "按住左键采集目标。",
                    "持续长按左键采集。",
                    "长按左键挖掘",
                ]:
                    yield f["off"], f["conf"], f["z"], phrase


def train():
    import sys

    anchored = "--anchor" in sys.argv
    tag = "anchor" if anchored else "pref"
    V.guard(True)
    ref = model()
    actor = Candidate(ref, ["replay44-22"])
    net = actor.nets["replay44-22"]
    neg = list(failed())
    pos = [e[:4] for e in recent() if e[-1] == "confirmed"]
    rng = np.random.default_rng(4451)
    anchor = [e[:4] for e in replay() if rng.random() < 0.085]
    if anchored:
        for i in [3, 4, 7, 8]:
            folder = D / f"mc{i}"
            for r in map(
                json.loads, (folder / "events.jsonl").read_text().splitlines()
            ):
                if not any(
                    b.get("look") or b.get("held") for b in r["receipt"]["applied"]
                ):
                    continue
                with np.load(folder / f"{r['i']}.npz") as f:
                    anchor.append((f["off"], f["conf"], f["z"], r["goal"]))
    loc, x, _ = zip(*(features(*e, actor.pan) for e in neg + pos + anchor))
    loc = mx.array(np.stack(loc))
    x = V.normalize(mx.array(np.stack(x)), **actor.norm)
    base = mx.stop_gradient(net(loc, x))
    mx.eval(base)
    idx = actor.vocab.index(json.dumps(gesture("LB", True)))
    wait = actor.vocab.index(json.dumps(gesture()))
    all_lb = [
        j for j, v in enumerate(actor.vocab) if any("LB" in sl for sl in json.loads(v))
    ]
    bad = len(neg)
    good = bad + len(pos)
    print("pairs", bad, len(pos), len(anchor))

    def loss(m):
        y = m(loc, x)
        scores = y.reshape(len(x), -1, len(actor.vocab))
        reject = mx.logsumexp(scores[:bad, :, all_lb].reshape(bad, -1), axis=1)
        abstain = scores[:bad, 0, wait]
        preference = mx.mean(mx.logaddexp(0.0, reject - abstain + 1.0))
        success = mx.mean(mx.logsumexp(y[bad:good], axis=1) - scores[bad:good, 0, idx])
        kl = mx.mean(
            mx.sum(
                mx.softmax(base[good:], axis=1)
                * (
                    nn.log_softmax(base[good:], axis=1)
                    - nn.log_softmax(y[good:], axis=1)
                ),
                axis=1,
            )
        )
        return preference + 0.9 * success + (15 if anchored else 3) * kl

    step = nn.value_and_grad(net, loss)
    opt = AdamW(0.00032, weight_decay=0.01)
    for i in range(32):
        v, g = step(net)
        opt.update(net, g)
        mx.eval(net.parameters(), opt.state, v)
        if i % 8 == 7:
            print(i + 1, v.item(), mx.get_peak_memory() / 2**30)
            net.save_weights(str(D / f"replay44-{tag}-{i + 1}.safetensors"))


if __name__ == "__main__":
    train()
