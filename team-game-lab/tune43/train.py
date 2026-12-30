"""One shared autoregressive Lumine2 adapter. Region labels are used only for training/evaluation."""

import os, sys, json, random, math
from pathlib import Path
from collections import Counter

HERE = Path(__file__).resolve().parent
LAB = Path(os.environ.get("REWARD_LAB", HERE.parent / "reward_lab")).resolve()
sys.path.insert(0, str(LAB))
from paths34 import guard, ROOT
from regions import region_for
from reward import reward, IDLE
import train34 as t
import mlx.core as mx, mlx.nn as nn
import numpy as np
from mlx.optimizers import AdamW


def risks(rows, ids, cache):
    tok = t.AutoTokenizer.from_pretrained(str(ROOT / "lumine2"), local_files_only=True)
    vocab = ids + [t.encode(tok, IDLE)[6], t.encode(tok, IDLE)[12]]
    stats = Counter()
    for r, data in zip(rows, cache):
        toks = t.encode(tok, r["action"])
        risk = np.zeros((len(toks), len(vocab) + 1), dtype=np.float32)
        region = region_for(r)
        # Exact prefix: alternatives keep the supervised suffix and change one token.
        # Exclude structural positions; keep cross entropy on the full generated sequence.
        for j, y in enumerate(toks):
            if y not in vocab:
                continue
            if j < 6 and not region and y not in [t.encode(tok, IDLE)[1]]:
                continue
            for k, token in enumerate(vocab):
                if y == token:
                    continue
                raw = tok.decode(
                    toks[:j] + [token] + toks[j + 1 : -1], skip_special_tokens=False
                )
                v = reward(r["action"], raw, region=region)
                risk[j, k] = 1 - v
                if region and r["split"] == "train":
                    stats[
                        "equivalent"
                        if v == 1
                        else "miss_distance"
                        if -1.5 < v < 0 and v != -1
                        else "other"
                    ] += 1
        yield mx.array(risk)
    print("training click alternatives", stats, flush=True)


def objective(ab, h, base, y, offset, other, decision, cost, weight, coef):
    z = base + mx.pad((h @ ab["A"]) @ ab["B"], [(0, 0), (0, 1)])
    lp = nn.log_softmax(base, axis=1)
    lq = nn.log_softmax(z, axis=1)
    kl = (mx.exp(lp) * (lp - lq)).sum(axis=1)
    # Minimize expected loss under the distribution of competing actions.
    expected = (mx.exp(lq) * cost).sum(axis=1)
    ce = -t.get(lq, y) + offset
    rival = t.get(z, mx.maximum(other, 0))
    miss = mx.where(
        other >= 0, mx.logaddexp(mx.array(0.0), rival - t.get(z, y) + 0.35), 0
    )
    return mx.sum(
        weight[:, 0] * (ce + 0.14 * kl)
        + weight[:, 1] * expected
        + weight[:, 2] * decision * miss
    )


def fit(rows, ids, shape, cache, tag, idle, wrong, wait, epochs=24):
    mx.random.seed(431)
    rng = random.Random(431)
    rank = 32
    ab = dict(
        A=mx.random.normal((shape[1], rank)) * 0.007, B=mx.zeros((rank, len(ids) + 2))
    )
    opt = AdamW(0.00016, weight_decay=0.01)
    step = mx.value_and_grad(objective)
    groups = Counter((r["group"], r["active"]) for r in rows if r["split"] == "train")
    train = [i for i, r in enumerate(rows) if r["split"] == "train"]

    def tensors(indices):
        weights = []
        for i in indices:
            r = rows[i]
            active = r["active"]
            group = r["group"]
            n = len(cache[i][0])
            total = sum(v for (g, a), v in groups.items() if group == g)
            mass = len(train) * t.MASS[group] / total / 48
            weights.extend(
                [[mass / n, mass * (wrong if active else wait) / n, mass * idle]] * n
            )
        return (
            *[mx.concatenate(v) for v in zip(*(cache[i] for i in indices))],
            mx.array(weights),
            mx.array(0.0),
        )

    best = float("inf")
    valid = [
        tensors(
            [
                i
                for i, r in enumerate(rows)
                if r["split"] == "valid" and r["group"] == g and r["active"] == a
            ]
        )
        for g, a in groups
    ]
    with open(tag + ".jsonl", "w") as f:
        for epoch in range(1, epochs + 1):
            guard()
            if epoch == 17:
                opt.learning_rate = 0.000055
            rng.shuffle(train)
            values = []
            for j in range(0, len(train), 48):
                loss, grad = step(ab, *tensors(train[j : j + 48]))
                ab = opt.apply_gradients(grad, ab)
                mx.eval(ab, opt.state, loss)
                values.append(loss.item())
            dev = []
            for batch in valid:
                h, b, y, offset, rival, decision, cost, _, _ = batch
                z = b + mx.pad((h @ ab["A"]) @ ab["B"], [(0, 0), (0, 1)])
                loss = nn.losses.cross_entropy(z, y, reduction="none") + offset
                risk = (mx.softmax(z, axis=1) * cost).sum(axis=-1)
                dev.append(
                    (
                        loss.mean()
                        + 0.35 * risk.mean()
                        + 0.45 * (loss * decision).sum() / decision.sum()
                    ).item()
                )
            score = np.mean(dev).item()
            if not math.isfinite(score):
                raise ArithmeticError()
            stats = dict(
                tag=tag,
                epoch=epoch,
                loss=np.mean(values).item(),
                score=score,
                dev=dev,
                peak=mx.get_peak_memory() / 2**30,
            )
            print(json.dumps(stats), file=f, flush=True)
            if score < best:
                best = score
                full = mx.zeros((rank, shape[0]))
                full[:, mx.array(ids + [sep, end])] = ab["B"]
                mx.save_safetensors(
                    tag + ".safetensors",
                    dict(A=ab["A"], B=full),
                    metadata={"epoch": str(epoch)},
                )
            if epoch % 4 == 0:
                print(tag, epoch, best, stats["peak"], flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    mx.set_memory_limit(7 * 2**30)
    mx.set_cache_limit(180 * 2**20)
    guard(True)
    rows = json.loads((LAB / "manifest.json").read_text())
    print(Counter((r["split"], r["active"], bool(region_for(r))) for r in rows))
    ids, shape, cache = t.prepare(rows)
    tok = t.AutoTokenizer.from_pretrained(str(ROOT / "lumine2"), local_files_only=True)
    sep, end = t.encode(tok, IDLE)[6], t.encode(tok, IDLE)[12]
    assert sum(bool(region_for(r)) for r in rows if r["split"] == "train") == 243
    danger = list(risks(rows, ids, cache))
    cache = [(*c, r) for c, r in zip(cache, danger)]
    for cfg in [
        ("ce43", 0.0, 0.0, 0.0),
        ("joint43", 0.036, 0.55, 2.0),
        ("wait43", 0.012, 0.65, 6.0),
        ("act43", 0.095, 1.3, 1.2),
    ]:
        fit(rows, ids, shape, cache, *cfg)
