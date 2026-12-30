"""Experimental single-step Lumine2 policy. A shared, learned packet vocabulary for every game."""

from pathlib import Path
import sys, os, json, hashlib
import numpy as np
from collections import Counter
import mlx.core as mx, mlx.nn as nn
from mlx.optimizers import AdamW

R = Path(
    os.environ.get("REWARD_LAB", Path(__file__).resolve().parents[1] / "reward_lab")
).resolve()
sys.path.insert(0, str(R))
from paths34 import feature, guard
from reward import reward, parse_action, is_idle, outcome
from regions import region_for
from hit_reward import region_loss


def text(prompt):
    # Feature hashing is independent of task, keyboard vocabulary and goal language.
    vector = np.zeros(1536, np.float32)
    for n in (1, 2, 3):
        for j in range(len(prompt) - n + 1):
            h = hashlib.blake2s(prompt[j : j + n].encode(), digest_size=4).digest()
            vector[int.from_bytes(h, "little") % len(vector)] += 1
    return vector / (np.linalg.norm(vector) + 1e-6)


def prefix(row):
    d = mx.load(str(feature(row)))
    if d["y"][0].item() != 248077:
        raise ValueError("unexpected action prefix")
    return np.asarray(d["h"][:2].astype(mx.float32)).flatten()


def key(a):
    x = a["mouse"]
    return json.dumps([bool(x["dx"] or x["dy"]), x["wheel"], a["keys_33ms"]])


def raw(token, point):
    move, wheel, keys = json.loads(token)
    dx, dy = map(round, point) if move else (0, 0)
    return (
        "<|action_start|>"
        + "<|action_sep|>".join(
            [f"{dx} {dy} {wheel}", *[" ".join(row) for row in keys]]
        )
        + "<|action_end|>"
    )


class Head(nn.Module):
    def __init__(self, n):
        super().__init__()
        self.visual = nn.Linear(8192, 128)
        self.lang = nn.Linear(1536, 64)
        self.norm = nn.LayerNorm(192)
        self.kind = nn.Linear(192, n)
        self.xy = nn.Linear(192, n * 2)

    def __call__(self, x, t):
        z = self.norm(mx.concatenate([self.visual(x), self.lang(t)], -1))
        z = nn.gelu(z)
        return self.kind(z), self.xy(z).reshape(len(x), -1, 2) * 160.0


def generate(net, x, t, vocab):
    logits, delta = net(x, t)
    ids = mx.argmax(logits, axis=1)
    xy = delta[mx.arange(len(x)), ids]
    return [raw(vocab[i], p) for i, p in zip(ids.tolist(), xy.tolist())]


def sample_score(rows, preds):
    counts = Counter()
    for r, s in zip(rows, preds, strict=True):
        v = reward(r["action"], s, region=region_for(r))
        counts["reward"] += v
        counts[outcome(v, s) if r["active"] else "wait" if v == 1 else "misfire"] += 1
    return counts


def train():
    os.umask(0o077)
    mx.set_cache_limit(96 * 2**20)
    mx.set_memory_limit(3 * 2**30)
    guard(True)
    rows = json.loads((R / "manifest.json").read_text())
    tr = [r for r in rows if r["split"] == "train"]
    va = [r for r in rows if r["split"] == "valid"]
    acts = [parse_action(r["action"]) for r in tr]
    vocab = sorted(set(map(key, acts)))
    n = len(tr)
    x = mx.array(np.stack([prefix(r) for r in tr + va]))
    mean = x[:n].mean(axis=0)
    std = mx.sqrt(((x[:n] - mean) ** 2).mean(axis=0) + 1e-5)
    x = mx.clip((x - mean) / std, -5, 5)
    t = mx.array(np.stack([text(r["goal"]) for r in tr + va])) * 40.0
    labels = mx.array([vocab.index(key(a)) for a in acts])
    waiting = mx.array([is_idle(a) for a in acts])
    no = vocab.index(
        key(
            parse_action(
                "<|action_start|>0 0 0" + "<|action_sep|>" * 6 + "<|action_end|>"
            )
        )
    )
    targets = []
    visible = []
    for r, a in zip(tr, acts, strict=True):
        d = a["mouse"]
        region = region_for(r)
        if region:
            u, v = region["origin"]
            targets.append(np.array(region["box"]) - [u, v, u, v])
        else:
            targets.append([d["dx"], d["dy"]] * 2)
        visible.append(region is not None)
    boxes = mx.array(np.stack(targets), dtype=mx.float32)
    mask = mx.array(visible)
    moved = mx.array([json.loads(k)[0] for k in vocab])
    Path("vocab.json").write_text(json.dumps(vocab))
    mx.save_safetensors("stats.safetensors", dict(mean=mean, std=std))
    for name, w_idle, w_false in [("spatial43", 1.0, 1.0), ("careful43", 0.65, 3.0)]:
        mx.random.seed(4311)
        net = Head(len(vocab))
        opt = AdamW(0.00035, weight_decay=0.04)

        def loss(model, i):
            logits, xy = model(x[i], t[i])
            y = labels[i]
            p = mx.softmax(logits, axis=-1)
            prob = p[mx.arange(len(i)), y]
            # Expected action penalty, with extra cost on avoidable waiting and unwanted input.
            cost = mx.where(
                waiting[i],
                w_false * (1.0 - p[:, no]),
                w_idle * p[:, no] + 1.5 * (1.0 - prob - p[:, no]),
            )
            displacement = xy[mx.arange(len(i)), y]
            d = boxes[i]
            region = region_loss(displacement, d)
            exact = mx.sqrt(mx.sum((displacement - d[:, :2]) ** 2, axis=1) + 0.01) / 160
            spatial = mx.where(moved[y], mx.where(mask[i], region, exact), 0.0)
            return mx.mean(
                nn.losses.cross_entropy(logits, y)
                + 0.6 * cost
                + spatial * (0.6 + 0.4 * prob)
            )

        step = nn.value_and_grad(net, loss)
        best = -float("inf")
        with open(name + ".jsonl", "w") as f:
            for epoch in range(1, 33):
                guard()
                if epoch == 20:
                    opt.learning_rate = 0.00009
                ids = mx.random.permutation(n)
                for j in range(0, n, 48):
                    v, g = step(net, ids[j : j + 48])
                    opt.update(net, g)
                    mx.eval(net.parameters(), opt.state, v)
                out = generate(net, x[n:], t[n:], vocab)
                stats = sample_score(va, out)
                print(
                    json.dumps(
                        dict(epoch=epoch, peak=mx.get_peak_memory() / 2**30, **stats)
                    ),
                    file=f,
                    flush=True,
                )
                if stats["reward"] > best:
                    best = stats["reward"]
                    net.save_weights(name + ".safetensors")
                    Path(name + ".json").write_text(
                        json.dumps(dict(epoch=epoch, pred=out, stats=stats))
                    )
            print(name, best, json.loads(Path(name + ".json").read_text())["stats"])


class Direct:
    def __init__(self, run):
        from predict34 import Decoder

        self.d = Decoder(["base"])
        self.vocab = json.loads((run / "vocab.json").read_text())
        self.norm = mx.load(str(run / "stats.safetensors"))
        self.nets = {}
        for name in ["spatial43", "careful43"]:
            net = Head(len(self.vocab))
            net.load_weights(str(run / (name + ".safetensors")))
            net.eval()
            self.nets[name] = net

    def run(self, frame, goal):
        from predict34 import engine, prepare_inputs

        d = self.d
        inputs = prepare_inputs(
            d.p,
            images=[engine.image(frame)],
            prompts=[engine.prompt(goal) + "<|action_start|>"],
            image_token_index=d.m.config.image_token_index,
            add_special_tokens=False,
        )
        inputs["mask"] = inputs.pop("attention_mask", None)
        x = inputs["input_ids"]
        assert x[0, -1].item() == 248077
        em = d.m.get_input_embeddings(**inputs)
        n = d.prefix.n
        assert x[0, :n].tolist() == d.prefix.tokens
        z = d.lm(
            x[:, n:],
            inputs_embeds=em.inputs_embeds[:, n:, :],
            position_ids=em.position_ids[..., n:],
            rope_deltas=em.rope_deltas,
            cache=d.clone(d.prefix.cache),
            skip_logits=True,
            return_hidden=True,
        )
        a = z.hidden_states[-1][:, -2:, :].astype(mx.float32).reshape(1, -1)
        h = mx.clip((a - self.norm["mean"]) / self.norm["std"], -5, 5)
        t = mx.array(text(goal))[None] * 40
        return {k: generate(m, h, t, self.vocab)[0] for k, m in self.nets.items()}


if __name__ == "__main__":
    train()
