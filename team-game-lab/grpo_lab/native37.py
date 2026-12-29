"""对 Lumine2 原生动作自回归采样，在冻结主干与上一轮适配器上训练低秩增量。"""

import json
import random
import math
import time
import hashlib
from collections import Counter
import numpy as np
from env37 import D, ARTIFACTS, guard, REFERENCE
from sample37 import Policy, mx
from judge import decode
import mlx.nn as nn
from mlx.optimizers import Adam


def idle(cmd):
    return cmd is not None and not (
        any(cmd["keys"]) or cmd["dx"] or cmd["dy"] or cmd.get("wheel", 0)
    )


def pressed(cmd):
    return {k for a in cmd["keys"] for k in a}


def grade(ref, raw):
    a = decode(raw)
    if a is None:
        return -1.6, "invalid"
    if idle(ref):
        return (1.0, "wait") if idle(a) else (-2.0, "unwanted")
    if idle(a):
        return -1.0, "idle"
    if a == ref:
        return 2.0, "exact"
    if a.get("wheel", 0) != ref.get("wheel", 0):
        return -1.3, "wrong"
    # 空间题对整段示范动作进行距离比较，只作为训练代理，不替代实际命中。
    if ref["dx"] or ref["dy"]:
        gap = math.hypot(a["dx"] - ref["dx"], a["dy"] - ref["dy"])
        before = math.hypot(ref["dx"], ref["dy"])
        if pressed(a) - pressed(ref):
            return -1.35, "wrong"
        if pressed(a) and gap > 22:
            return -1.3, "wrong"
        if pressed(a) == pressed(ref) and gap <= 18:
            return 1.65, "near"
        if gap < before * 0.95:
            return min(0.85, 1.0 - gap / before), "progress"
        return -1.15, "wrong"
    if pressed(ref) == pressed(a) and not (a["dx"] or a["dy"]):
        durations = lambda c: sum(len(x) for x in c["keys"])
        return 0.95 - min(0.8, 0.14 * abs(durations(ref) - durations(a))), "key"
    if pressed(a) and pressed(a) < pressed(ref):
        return -0.55, "partial"
    return -1.2, "wrong"


class Actor(Policy):
    def __init__(self):
        super().__init__()
        tok = self.p.tokenizer
        data = json.loads((ARTIFACTS / "manifest.json").read_text())
        self.rows = [r for r in data if r["split"] == "train"]
        vals = sorted(
            {
                t
                for r in self.rows
                for t in tok.encode(
                    r["action"] + "<|im_end|>", add_special_tokens=False
                )
            }
        )
        self.vocab = vals
        self.sel = mx.array(vals)
        self.width = len(vals)
        self.start = tok.convert_tokens_to_ids("<|action_start|>")
        self.stop = tok.convert_tokens_to_ids("<|action_end|>")
        self.q = tuple(
            getattr(self.head, k)[self.sel] for k in ("weight", "scales", "biases")
        )
        self.b = self.adapter["B"][:, self.sel]
        mx.eval(self.q, self.b)

    def decode_group(
        self, frame, goal, temps, seed, adapters=None, collect=False, paired=0
    ):
        guard()
        mx.random.seed(seed)
        h, cache, rope = self.context(frame, goal)
        h0 = h[0]
        first = self.lm(
            mx.array([[self.start]]),
            cache=cache,
            rope_deltas=rope,
            skip_logits=True,
            return_hidden=True,
        )
        h = first.hidden_states[-1][:, -1, :]
        h01 = mx.stack([h0, h[0]]).astype(mx.float32)
        batch = len(temps)
        if batch > 1:
            nc = self.lm.make_cache()
            for c, src in zip(nc, cache):
                c.state = [mx.repeat(x, batch, axis=0) for x in src.state]
            cache = nc
            h = mx.repeat(h, batch, axis=0)
            if rope is not None:
                rope = mx.repeat(rope, batch, axis=0)
        t = mx.array(temps, dtype=mx.float32)[:, None]
        done = [False] * batch
        ids = [[self.start] for _ in temps]
        trace = []
        for j in range(32):
            z = mx.quantized_matmul(h, *self.q, transpose=True, group_size=64, bits=8)
            base = (z + ((h @ self.adapter["A"]) @ self.b).astype(z.dtype)).astype(
                mx.float32
            )
            x = h.astype(mx.float32)
            logits = base
            if isinstance(adapters, dict):
                logits = base + (x @ adapters["A"]) @ adapters["B"]
            if isinstance(adapters, list):
                logits = base + mx.stack(
                    [
                        (x[i] @ ab["A"]) @ ab["B"]
                        if ab is not None
                        else mx.zeros_like(base[i])
                        for i, ab in enumerate(adapters)
                    ]
                )
            scores = logits / mx.where(t > 0, t, 1.0)
            if paired:
                assert not collect and 2 * paired == batch
                noise = mx.random.gumbel((paired, self.width))
                sampled = mx.argmax(scores + mx.concatenate([noise, noise]), axis=-1)
            else:
                sampled = mx.random.categorical(scores)
            local = mx.where(t[:, 0] > 0, sampled, mx.argmax(logits, axis=-1))
            tokens = self.sel[local]
            if collect:
                old = gather(nn.log_softmax(scores, axis=-1), local)
                trace.append(
                    (
                        x,
                        base,
                        local,
                        old,
                        mx.array([int(not d) for d in done], dtype=mx.float32),
                    )
                )
            for i, k in enumerate(tokens.tolist()):
                if done[i]:
                    continue
                if k in self.eos:
                    done[i] = True
                else:
                    ids[i].append(k)
                    if k == self.stop:
                        done[i] = True
            if all(done) or j == 31:
                break
            out = self.lm(
                tokens[:, None],
                cache=cache,
                rope_deltas=rope,
                skip_logits=True,
                return_hidden=True,
            )
            h = out.hidden_states[-1][:, -1, :]
        raw = [self.p.tokenizer.decode(seq, skip_special_tokens=False) for seq in ids]
        if collect:
            trace = tuple(mx.stack(a, axis=1) for a in zip(*trace))
            mx.eval(trace)
        return raw, trace, h01


def gather(a, y):
    return mx.take_along_axis(a, y[..., None], axis=-1)[..., 0]


def loss(ab, x, base, choice, old, mask, adv, temp, beta):
    scaled = (base + ((x @ ab["A"]) @ ab["B"])) / temp
    lp = nn.log_softmax(scaled, axis=-1)
    ref = nn.log_softmax(base / temp, axis=-1)
    ratio = mx.exp(gather(lp, choice) - old)
    clipped = mx.clip(ratio, 0.8, 1.2)
    kl = mx.sum(mx.exp(lp) * (lp - ref), axis=-1)
    gain = mx.minimum(ratio * adv[:, None], clipped * adv[:, None])
    return mx.mean(mx.sum(mask * (beta * kl - gain), axis=1) / mx.sum(mask, axis=1))


def standardized(rs):
    x = np.asarray(rs, dtype=np.float32)
    return (x - x.mean()) / (x.std() + 1.0e-6) if x.std() > 1.0e-6 else np.zeros_like(x)


def schedule(rows, steps):
    rng = random.Random(3701)
    pools = {}
    for i, r in enumerate(rows):
        if r["group"] == "instruction" and r["active"]:
            key = "key"
        elif not r["active"]:
            key = "wait"
        elif r["group"] == "arcade":
            key = "arcade"
        else:
            key = "point"
        pools.setdefault(key, []).append(i)
    for indices in pools.values():
        rng.shuffle(indices)
    for _ in range(steps):
        indices = [
            pools[k].pop() for k in ("key", "key", "arcade", "wait", "point", "point")
        ]
        yield [rows[i] for i in indices]


def train(steps=32):
    logfile = D / "training.jsonl"
    actor = Actor()
    params = {
        "A": mx.random.normal((4096, 12), key=mx.random.key(37)) * 0.005,
        "B": mx.zeros((12, actor.width)),
    }
    opt = Adam(learning_rate=0.00029)
    if logfile.exists():
        raise FileExistsError("use a new run directory")
    update = mx.value_and_grad(loss)
    stats = Counter()
    for step, rows in enumerate(schedule(actor.rows, steps), 1):
        guard()
        t = time.monotonic()
        temp = (1.15, 1.25, 1.05, 1.20)[(step - 1) % 4]
        traces = []
        details = []
        for i, r in enumerate(rows):
            assert (
                hashlib.sha256(open(r["frame"], "rb").read()).hexdigest() == r["sha256"]
            )
            raw, trace, _ = actor.decode_group(
                r["frame"], r["goal"], [temp] * 8, 370000 + step * 8 + i, params, True
            )
            ref = decode(r["action"])
            if ref is None:
                raise ValueError("bad demonstration")
            rew, outcomes = zip(*(grade(ref, c) for c in raw))
            stats.update(outcomes)
            adv = standardized(rew)
            details.append(
                dict(
                    id=r.get("id"),
                    outcomes=outcomes,
                    rewards=rew,
                    group=r["group"],
                    frame=r["sha256"],
                    variance=float(np.var(rew)),
                )
            )
            if not np.any(adv):
                continue
            traces.append((*trace, mx.array(adv)))
        losses = []
        if traces:
            length = max(row[0].shape[1] for row in traces)

            def pad(x):
                if x.ndim == 1:
                    return x
                return mx.pad(
                    x, [(0, 0), (0, length - x.shape[1])] + [(0, 0)] * (x.ndim - 2)
                )

            batch = [
                mx.concatenate([pad(x) for x in col], axis=0) for col in zip(*traces)
            ]
            mx.eval(batch)
            for _ in range(3):
                value, grad = update(params, *batch, temp, 0.06)
                params = opt.apply_gradients(grad, params)
                mx.eval(params, opt.state, value)
                losses.append(value.item())
                if not math.isfinite(losses[-1]):
                    raise ArithmeticError("nonfinite")
        report = dict(
            step=step,
            temp=temp,
            groups=details,
            updates=len(losses),
            loss=losses,
            peak=round(mx.get_peak_memory() / 2**30, 3),
            sec=round(time.monotonic() - t, 2),
        )
        with logfile.open("a") as out:
            print(json.dumps(report), file=out)
        print(
            step,
            report["sec"],
            report["peak"],
            len(traces),
            losses,
            dict(stats),
            flush=True,
        )
        if step % 8 == 0 or step == steps:
            mx.save_safetensors(
                str(D / f"grpo{step}.safetensors"),
                params,
                metadata=dict(
                    mode="action_vocab",
                    vocab=json.dumps(actor.vocab),
                    reference=REFERENCE,
                ),
            )
    print("complete", steps, flush=True)


if __name__ == "__main__":
    train()
