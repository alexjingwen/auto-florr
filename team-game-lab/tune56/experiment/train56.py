"""Token GRPO for Qwen's constrained command decoder.
The transformer is frozen. Every non-forced token contributes to output.weight
LoRA. No scorer model, hidden answer hints or game-specific channels.
"""

from pathlib import Path
import numpy as np, json, math, sys, collections, os
from policy56 import load, softmax, distribution
from reward56 import score


def read(f):
    with np.load(f, allow_pickle=False) as data:
        e = json.loads(str(data["info"]))
        e["nodes"] = [tuple(data[f"{i}{k}"] for k in "hip") for i in range(e["nodes"])]
    e["id"] = f.stem
    e["live"] = "results" in e["meta"]
    if e["live"]:
        for r in e["meta"]["results"]:
            if "kind" not in r:
                r["kind"] = (
                    "craft"
                    if r["label"].startswith("合成 ")
                    else "wait"
                    if r["label"] == "等待观察"
                    else "other"
                )
        e["reward"] = [score(r) for r in e["meta"]["results"]]
    return e


def ratios(path, now, old):
    return [now[int(i)][a] / old[int(i)][a] for i, a in path.items()]


def sampled_gradient(p, old, pref, adv, act, weight, eps=0.2, beta=0.04):
    # d min(r*A,clip(r)*A)/dz, plus exact categorical forward KL at visited prefix.
    ratio = p[act] / old[act]
    ok = ((adv >= 0) & (ratio <= 1 + eps)) | ((adv < 0) & (ratio >= 1 - eps))
    direct = np.bincount(act, weights=adv * weight * ratio * ok, minlength=len(p))
    g = direct - direct.sum() * p
    lr = np.log(p / pref)
    return g - beta * weight.sum() * p * (lr - p @ lr)


def prepare(e, base, model, scale, rng):
    # Real outcomes must come from executing this behavior policy. Cached branches
    # of auxiliary games can be resampled on policy because their rewards are known.
    logits = []
    ref = []
    old = []
    for h, ids, prob in e["nodes"]:
        raw = base[ids] @ h
        logits.append(raw.astype(np.float64))
        ref.append(softmax(raw / e["temp"]))
        p = distribution(base, h, ids, model, e["temp"])
        if e["live"] and not np.allclose(p, prob, atol=2e-5, rtol=5e-5):
            raise ValueError(f"{e['id']}: off-policy rollout")
        old.append(p)
    if model is not None and not e["live"] and e["split"] == "train":
        ps = e["meta"]["paths"]
        labels = list(ps)
        chance = np.array(
            [math.prod(old[int(i)][j] for i, j in ps[t].items()) for t in labels]
        )
        assert abs(chance.sum() - 1) < 1e-5
        draws = rng.choice(len(labels), 16, p=chance / chance.sum())
        e["paths"] = [ps[labels[j]] for j in draws]
        e["reward"] = [
            np.dot(e["meta"]["grades"][labels[j]], [1, -1.5, -0.4, -0.2, -0.8])
            for j in draws
        ]
    rewards = np.asarray(e["reward"], float)
    # The small floor stabilizes near-ties caused by floating health differences.
    adv = (rewards - rewards.mean()) / max(0.05, rewards.std())
    e.update(raw=logits, old=old, ref=ref, adv=adv)
    e["uses"] = []
    for i in range(len(logits)):
        obs = [
            (adv[k], path[str(i)], scale / (len(adv) * len(path)))
            for k, path in enumerate(e["paths"])
            if str(i) in path
        ]
        if not obs:
            e["uses"].append(None)
            continue
        u, j, w = zip(*obs)
        e["uses"].append((np.array(u), np.array(j), np.array(w)))


def update(batch, base, init=None, steps=6, lr=0.003, beta=0.04, seed=56):
    rng = np.random.default_rng(seed)
    assert all(e["split"] == "train" for e in batch)
    rank = 8
    scale = 0.02
    ids = np.unique(np.concatenate([t[1] for e in batch for t in e["nodes"]]))
    if init is None:
        A = rng.normal(0, 0.01, (rank, base.shape[1]))
        B = np.zeros((len(ids), rank))
    else:
        assert np.isclose(init[2], scale)
        ids = np.union1d(ids, np.nonzero(np.any(init[1] != 0, axis=1))[0])
        A = init[0].copy().astype(float)
        B = init[1][ids].copy().astype(float)
    freq = collections.Counter("live" if e["live"] else e["game"] for e in batch)
    assert freq["live"] and len(freq) > 3
    for e in batch:
        bucket = "live" if e["live"] else e["game"]
        weight = (
            0.55
            if e["live"]
            else 0.2
            if bucket == "minecraft"
            else 0.25 / (len(freq) - 2)
        ) / freq[bucket]
        prepare(e, base, init, weight, rng)
        e["ix"] = [np.searchsorted(ids, t[1]) for t in e["nodes"]]
    m = [np.zeros_like(x) for x in (A, B)]
    v = [x.copy() for x in m]
    for step in range(1, steps + 1):
        dA = np.zeros_like(A)
        dB = np.zeros_like(B)
        for e in batch:
            for i, ((h, row, _), use, ix) in enumerate(
                zip(e["nodes"], e["uses"], e["ix"])
            ):
                if use is None:
                    continue
                z = A @ h
                p = softmax((e["raw"][i] + scale * (B[ix] @ z)) / e["temp"])
                g = (
                    sampled_gradient(p, e["old"][i], e["ref"][i], *use, beta=beta)
                    * scale
                    / e["temp"]
                )
                dA += np.outer(g @ B[ix], h)
                dB[ix] += np.outer(g, z)
        for j, (d, X) in enumerate(zip((dA, dB), (A, B))):
            m[j] = 0.9 * m[j] + 0.1 * d
            v[j] = 0.99 * v[j] + 0.01 * d * d
            X += lr * m[j] / (1 - 0.9**step) / (np.sqrt(v[j] / (1 - 0.99**step)) + 1e-8)
        yield dict(A=A.astype("f"), B=B.astype("f"), ids=ids, scale=scale)


def model_of(w, base):
    b = np.zeros((len(base), len(w["A"])), dtype="f")
    b[w["ids"]] = w["B"]
    return w["A"], b, w["scale"]


def evaluate(rows, base, model, split):
    hits = collections.defaultdict(list)
    kl = []
    changes = 0
    paired = []
    relative = []
    risk = 0
    for e in rows:
        if e["split"] != split:
            continue
        probs = []
        prior = []
        for h, ids, old in e["nodes"]:
            p = distribution(base, h, ids, model, e["temp"])
            q = distribution(base, h, ids, None, e["temp"])
            probs.append(p)
            prior.append(q)
            kl.append(p @ np.log(p / q))
        if e["live"]:
            w = np.array(
                [
                    math.prod(ratios(t, probs, [n[2] for n in e["nodes"]]))
                    for t in e["paths"]
                ]
            )
            re = np.array(e["reward"])
            paired.append(float((re @ w) / w.sum()))
            relative.append(float(paired[-1] - re.mean()))
        else:

            def choose(ps):
                return next(
                    s
                    for s, path in e["meta"]["paths"].items()
                    if all(int(ps[int(i)].argmax()) == a for i, a in path.items())
                )

            pick = choose(probs)
            changes += int(pick != choose(prior))
            grad = e["meta"]["grades"][pick]
            hits[e["game"]].append(grad[0])
            risk += grad[1]
    n = sum(len(v) for v in hits.values())
    return dict(
        total=n,
        hits=int(sum(sum(v) for v in hits.values())),
        risk=int(risk),
        changed=changes,
        per={k: [int(sum(v)), len(v)] for k, v in hits.items()},
        kl=float(np.mean(kl)) if kl else 0.0,
        groups=len(paired),
        paired=float(np.mean(paired)) if paired else 0.0,
        shift=float(np.mean(relative)) if relative else 0.0,
    )


def dataset(folder="real"):
    return [read(p) for d in ("aux", folder) for p in sorted(Path(d).glob("*.npz"))]


def main(tag, folder="real", parent=None):
    rows = dataset(folder)
    # A stochastic outcome difference between identical strategy texts is not a
    # contrast between strategies. Keep it in the audit, out of the optimizer.
    train = [
        e
        for e in rows
        if e["split"] == "train" and (not e["live"] or e["meta"]["unique"] > 1)
    ]
    base, initial = load(".", parent)
    out = Path(tag)
    out.mkdir(exist_ok=True)
    reports = []
    best = -math.inf
    live = [e for e in train if e["live"]]
    print(
        "groups",
        len(train),
        len(live),
        "differing real",
        sum(np.ptp(x["reward"]) > 0 for x in live),
        flush=True,
    )
    assert not (
        {e["meta"].get("group") for e in train if not e["live"]}
        & {
            e["meta"].get("group")
            for e in rows
            if e["split"] != "train" and not e["live"]
        }
    )
    assert not (
        {e["meta"]["digest"] for e in live}
        & {e["meta"]["digest"] for e in rows if e["split"] != "train" and e["live"]}
    )

    def record(name, m):
        r = dict(
            name=name,
            train=evaluate(train, base, m, "train"),
            dev=evaluate(rows, base, m, "dev"),
        )
        reports.append(r)
        a, b = r["train"], r["dev"]
        value = (
            b["hits"] / max(1, b["total"])
            - 0.1 * b["risk"]
            + b["shift"]
            + 0.25 * a["shift"]
            - 0.18 * b["kl"]
            - 0.04 * a["kl"]
        )
        print(
            name,
            a["hits"],
            b["hits"],
            round(a["shift"], 5),
            round(b["shift"], 5),
            round(a["kl"], 5),
            round(value, 6),
            flush=True,
        )
        return value

    record("base", None)
    if initial:
        record("parent", initial)
    for k, (lr, penalty) in enumerate(((0.002, 0.08), (0.005, 0.04), (0.009, 0.10))):
        for step, w in enumerate(update(train, base, initial, 8, lr, penalty), 1):
            if step not in (2, 4, 6, 8):
                continue
            name = f"g{k}-{step}"
            m = model_of(w, base)
            v = record(name, m)
            if (
                v > best
                and reports[-1]["train"]["kl"] < 0.10
                and reports[-1]["dev"]["kl"] < 0.06
            ):
                best = v
                choice = name
                np.savez(out / "adapter.npz", **w)
    _, chosen = load(out.parent, str(out / "adapter.npz"))
    report = dict(selected=choice, groups=[e["id"] for e in live], metrics=reports)
    if os.getenv("FINAL_EVAL") == "1":
        report["final"] = {
            sp: {
                k: evaluate(rows, base, m, sp)
                for k, m in [("base", None), ("trained", chosen)]
            }
            for sp in ("test", "challenge")
        }
    (out / "report.json").write_text(json.dumps(report, indent=2))
    print("selected", choice)


if __name__ == "__main__":
    main(*sys.argv[1:])
