"""Four adaptation strategies for the joint location/gesture policy, fixed A16 anchor."""

import json
import os
from collections import Counter
from pathlib import Path

from fit47 import augment, supervised
from mlx.utils import tree_flatten, tree_map
from train47 import (
    TAG,
    AdamW,
    Candidate,
    D,
    T,
    V,
    failed,
    gesture,
    model,
    mx,
    nn,
    np,
    prepare,
    replay,
)


def weights(games, keys):
    cg, ck = Counter(games), Counter(keys)
    w = np.array([(cg[g] * ck[k]) ** (-0.35) for g, k in zip(games, keys)], dtype="f")
    w = np.clip(w / w.mean(), 0.4, 3.0)
    return w / w.mean()


def project(task, anchor):
    def dot(u, v):
        return sum(
            mx.sum(t) for _, t in tree_flatten(tree_map(lambda x, y: x * y, u, v))
        )

    coeff = mx.minimum(dot(task, anchor), 0.0) / (dot(anchor, anchor) + 1e-10)
    return tree_map(lambda t, r: t + (12.0 - coeff) * r, task, anchor), coeff


class LowRank(nn.Module):
    def __init__(self, base, rank):
        super().__init__()
        self.base = base
        self.base.freeze()
        o, i = base.weight.shape
        self.left = mx.zeros((o, rank))
        self.right = mx.random.normal((rank, i)) * (1.0 / i**0.5)

    def __call__(self, x):
        return self.base(x) + (x @ self.right.T) @ self.left.T

    def merge(self):
        target = nn.Linear(self.right.shape[1], self.left.shape[0])
        target.weight = self.base.weight + self.left @ self.right
        target.bias = self.base.bias
        return target


def main():
    V.guard(True)
    mx.set_cache_limit(120 * 2**20)
    rng = np.random.default_rng(4751)
    mx.random.seed(4801)
    a = Candidate(model(), [TAG])
    dat = list(
        map(
            json.loads,
            (Path(os.environ["LAST"]) / "full_fit.jsonl").read_text().splitlines(),
        )
    )
    joint = list(supervised(dat))
    aug = list(augment(dat))
    extra = joint + aug
    old = [e for e in replay() if rng.random() < 0.14]
    for e in failed():
        old.append((*e, [0, 0], gesture(), None, "old_negative"))
    n = len(extra)
    loc, x, cost, gid, _ = prepare(a.vocab, a.pan, lambda: iter(extra + old))
    x = V.normalize(x, **a.norm)
    base = mx.stop_gradient(a.nets[TAG](loc, x))
    mx.eval(base)
    games = [r["game"] for r in dat] + [
        "mc" if e[-1] in ("press", "wrong_gesture") else "lights" for e in aug
    ]
    weight = mx.array(weights(games, gid[:n].tolist()))
    t = cost[:n]
    eq = t == t.min(axis=1, keepdims=True)
    bad = mx.where(t >= 1.5, base[:n], -1e9).argmax(axis=1)

    # A16's own predictions supply hard negatives. Ignore near-equivalent clicks.
    def gap(scores):
        return (
            mx.logsumexp(mx.where(eq, scores, -1e9), axis=1)
            - mx.take_along_axis(scores, bad[:, None], axis=1)[:, 0]
        )

    ref = gap(base[:n])
    negatives = (t >= 1.5).any(axis=1)
    print("joint / aug / anchors", len(joint), len(aug), len(old), flush=True)
    for mode in os.getenv("MODES", "b,h,l,p").split(","):
        V.guard(True)
        net = Candidate(a, [TAG]).nets[TAG]
        if mode == "l":
            net.freeze()
            net.context_proj = LowRank(net.context_proj, 8)
            assert {k for k, _ in tree_flatten(net.trainable_parameters())} == {
                "context_proj.left",
                "context_proj.right",
            }

        def loss(m, part="both", mode=mode):
            if part == "anchor":
                y = m(loc[n:], x[n:])
            elif part == "task":
                s = m(loc[:n], x[:n])
            else:
                full = m(loc, x)
                s, y = full[:n], full[n:]
            if part != "task":
                kl = mx.mean(
                    mx.sum(
                        mx.softmax(base[n:], axis=1)
                        * (
                            nn.log_softmax(base[n:], axis=1) - nn.log_softmax(y, axis=1)
                        ),
                        axis=1,
                    )
                )
                if part == "anchor":
                    return kl
            ce = mx.logsumexp(s, axis=1) - mx.logsumexp(mx.where(eq, s, -1e9), axis=1)
            risk = mx.sum(mx.softmax(s, axis=1) * t, axis=1)
            marginal = mx.logsumexp(s.reshape(n, -1, len(a.vocab)), axis=1)
            key = nn.losses.cross_entropy(
                marginal, gid[:n].astype(mx.int32), reduction="none"
            )
            per = ce + 0.85 * risk + 0.8 * key
            if mode == "b":
                per = per * weight
            if mode == "h":
                per = per + 1.25 * mx.where(
                    negatives, mx.logaddexp(0.0, -0.6 * (gap(s) - ref)), 0.0
                )
            if part == "task":
                return per.mean()
            return per.mean() + 12 * kl

        step = nn.value_and_grad(net, loss)
        opt = AdamW(
            0.002 if mode == "l" else 0.00028,
            weight_decay=0.0 if mode == "l" else 0.002,
        )
        conflicts = 0
        for i in range(64):
            if mode == "p":
                task, gt = step(net, "task")
                kl, ga = step(net, "anchor")
                g, coef = project(gt, ga)
                conflicts += int(coef.item() < 0)
                v = task + 12 * kl
            else:
                v, g = step(net)
            opt.update(net, g)
            mx.eval(net.parameters(), opt.state, v)
            if i + 1 in (8, 24, 48, 64):
                name = f"replay44-48-{mode}{i + 1}.safetensors"
                if mode == "l":
                    layer = net.context_proj
                    net.context_proj = layer.merge()
                net.save_weights(str(T / name))
                if mode == "l":
                    net.context_proj = layer
                if not (D / name).exists():
                    (D / name).symlink_to(T / name)
                assert (D / name).samefile(T / name)
                print(
                    name, v.item(), mx.get_peak_memory() / 2**30, conflicts, flush=True
                )
                V.guard(True)


if __name__ == "__main__":
    main()
