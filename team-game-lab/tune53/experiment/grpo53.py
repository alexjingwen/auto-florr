"""One-step GRPO on the restricted A/B/C/D rows of a frozen Qwen output matrix.

The context and candidate order form one question. The completion is one
categorical token. Labels stay outside the prompt. No image/action model changes.
"""

from pathlib import Path
import collections, json
import numpy as np

W = np.load("head.npy").astype(np.float64)
examples = json.loads(Path("balanced.json").read_text())
out = Path("output")
out.mkdir(exist_ok=True)
reward_map = {
    "goal": [1, 0, 0, 0, 0],
    "idle": [1, -0.4, -0.6, -1.1, -0.35],
    "effect": [1, -2.4, -0.7, -0.25, -1.1],
}


def validate_rewards(weights):
    for name, w in weights.items():
        w = np.asarray(w)
        if (
            w.shape != (5,)
            or not np.isfinite(w).all()
            or w[0] <= 0
            or np.any(w[1:] > 0)
            or (name != "goal" and np.any(w[1:] >= 0))
        ):
            raise ValueError(f"wrong reward sign: {name}")


validate_rewards(reward_map)


def load(split, perm):
    rows = [r for r in examples if r["split"] == split]
    fs = [np.load(f"features/{perm}" + r["id"] + ".npz") for r in rows]
    groups = np.array([r["game"] for r in rows])
    h = np.stack([f["x"] for f in fs]).astype(np.float64)
    g = np.stack([np.asarray(r["grades"])[f["order"]] for f, r in zip(fs, rows)])
    for f in fs:
        f.close()
    assert h.shape[1] == 2048 and g.shape == (len(rows), 4, 5)
    return h, g, groups


def probs(x):
    z = x - x.max(1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(1, keepdims=True)


def metrics(batch, delta):
    x, grades, groups = batch
    y = x @ (W + delta).T
    chosen = grades[np.arange(len(y)), y.argmax(1)]
    acc = chosen[:, 0] == 1
    per = {g: float(acc[groups == g].mean()) for g in sorted(set(groups))}
    p = probs(y)
    q = probs(x @ W.T)
    return dict(
        n=len(x),
        hits=int(acc.sum()),
        accuracy=round(float(acc.mean()), 5),
        macro=round(float(np.mean(list(per.values()))), 5),
        risk=int(chosen[:, 1].sum()),
        repeat=int(chosen[:, 2].sum()),
        idle=int(chosen[:, 3].sum()),
        wrong=int(chosen[:, 4].sum()),
        mean_kl=round(float(np.mean((p * np.log(p / q)).sum(1))), 6),
        per_game=per,
    )


def gradient(p, ref, initial, adv, counts, beta=0.045, eps=0.2):
    ratio = p / initial
    mask = ((adv >= 0) & (ratio <= 1 + eps)) | ((adv < 0) & (ratio >= 1 - eps))
    terms = (counts / counts.sum(1, keepdims=True)) * adv * ratio * mask
    direct = terms - p * terms.sum(1, keepdims=True)
    lr = np.log(p / ref)
    return direct - beta * p * (lr - (p * lr).sum(1, keepdims=True))


def train(tr, w, temp, seed, steps=80):
    rng = np.random.default_rng(seed)
    x, g, games = tr
    # LoRA B @ A. Rescale rows to make the step size independent of input RMS.
    scale = 1 / np.sqrt(np.mean(np.sum(x * x, axis=1)))
    A = rng.normal(0, 0.15, (2, x.shape[1]))
    B = np.zeros((4, 2))
    names = sorted(set(games))
    indices = [np.flatnonzero(games == name) for name in names]
    reward = g @ w
    moments = [[np.zeros_like(z), np.zeros_like(z)] for z in [A, B]]
    k = 0
    for step in range(steps):
        ix = np.concatenate([rng.choice(m, 4) for m in indices])
        h = x[ix]
        base = h @ W.T
        initial = probs((base + scale * h @ A.T @ B.T) / temp)
        ref = probs(base / temp)
        counts = np.stack([rng.multinomial(16, row) for row in initial])
        avg = (counts * reward[ix]).sum(1, keepdims=True) / 16
        centered = reward[ix] - avg
        adv = centered / np.sqrt(
            0.0001 + (counts * centered**2).sum(1, keepdims=True) / 16
        )
        for _ in range(3):
            k += 1
            p = probs((base + scale * h @ A.T @ B.T) / temp)
            dz = gradient(p, ref, initial, adv, counts) / (temp * len(ix))
            dW = scale * dz.T @ h
            for z, dz, (m, v) in zip([A, B], [B.T @ dW, dW @ A.T], moments):
                m *= 0.9
                m += 0.1 * dz
                v *= 0.99
                v += 0.01 * dz**2
                z += 0.012 * (m / (1 - 0.9**k)) / (np.sqrt(v / (1 - 0.99**k)) + 1e-8)
        if step + 1 in [10, 30, 50, 80]:
            yield step + 1, scale * B @ A, A.copy(), B.copy() * scale


def cat(x, y):
    return tuple(np.concatenate(a, axis=0) for a in zip(x, y))


def main():
    trainset = cat(load("train", "fixed"), load("train", "flip"))
    dev = cat(load("dev", "fixed"), load("dev", "flip"))
    results = []
    weights = {}
    for name, w in reward_map.items():
        for temp in (1.3, 2.3):
            seeds = [53, 91, 157]
            for seed in seeds:
                for step, d, a, b in train(trainset, w, temp, seed):
                    tag = f"{name}_{temp}_{seed}_{step}"
                    weights[tag] = (d, a, b)
                    results.append(
                        dict(
                            id=tag,
                            reward=name,
                            temperature=temp,
                            seed=seed,
                            step=step,
                            dev=metrics(dev, d),
                            train=metrics(trainset, d),
                        )
                    )

    def score(r):
        m = r["dev"]
        return (
            m["macro"]
            - 0.06 * m["mean_kl"]
            - (1.4 * m["risk"] + 0.12 * m["wrong"] + 0.12 * m["repeat"]) / m["n"]
        )

    combos = collections.defaultdict(list)
    for r in results:
        combos[r["reward"], r["temperature"], r["step"]].append(r)
    ranking = []
    for group, rr in combos.items():
        scores = [score(r) for r in rr]
        ranking.append(
            dict(
                setting=list(group),
                objective=float(np.mean(scores) - np.std(scores)),
                macro=float(np.mean([r["dev"]["macro"] for r in rr])),
            )
        )
    ranking.sort(key=lambda r: r["objective"], reverse=True)
    chosen = sorted(combos[tuple(ranking[0]["setting"])], key=score)[1]
    d, a, b = weights[chosen["id"]]
    # The held-out split is evaluated only for the chosen policy and the reference.
    tests = {
        key: load(*key.split("/"))
        for key in ["test/fixed", "test/flip", "challenge/fixed"]
    }
    compare = {
        key: {"reference": metrics(v, 0), "adapter": metrics(v, d)}
        for key, v in tests.items()
    }
    for key in ["train", "dev"]:
        compare[key] = {
            "reference": metrics(load(key, "fixed"), 0),
            "adapter": metrics(load(key, "fixed"), d),
        }
    np.savez(
        out / "planner53.npz",
        A=a.astype("float32"),
        B=b.astype("float32"),
        tokens=np.arange(32, 36),
    )
    summary = dict(
        comparison=compare,
        selected=chosen["id"],
        ranking=ranking,
        settings=results,
        rewards=reward_map,
    )
    (out / "grpo.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print(chosen["id"])
    for k, m in compare.items():
        print(
            k,
            [
                (a["hits"], a["n"], a["macro"], a["risk"], a["idle"], a["wrong"])
                for a in m.values()
            ],
        )


if __name__ == "__main__":
    main()
