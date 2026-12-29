"""对三个互斥的错误成本做全因子试验，数据顺序和每轮优化器步数一致。"""

import os, json, random, itertools, math, hashlib, time, argparse
from collections import Counter
from paths34 import HERE, guard
import train34 as base
from train34 import mx, nn, Adam, MASS, get, logits

OUT = HERE / "search35"
EPOCHS = 24
SEED = 3509
SCALE = 0.12


def plans():
    # +1 的正示范项固定。三项负回报的绝对值分别加权对应的偏好损失。
    yield "r35control", (0.0, 0.0, 0.0)
    for i, cell in enumerate(
        itertools.product((0.10, 0.50, 1.0), (1.0, 2.0, 4.0), (1.0, 4.0, 10.0))
    ):
        yield "r35_%02d" % i, cell


def refine():
    # 细查粗网格最优点外侧，并保留完全关闭漏操作项的消融。
    for i, cell in enumerate(
        itertools.product((0.0, 0.04, 0.10), (0.25, 1.0), (15.0, 30.0))
    ):
        yield "r35_x%02d" % i, cell


def loss(ab, h, b, y, offset, rival, decision, weights, cost):
    z = logits(ab, h, b)
    lp = nn.log_softmax(b, axis=1)
    lq = nn.log_softmax(z, axis=1)
    positive = offset - get(lq, y)
    kl = (mx.exp(lp) * (lp - lq)).sum(axis=1)
    # 排除示范、空包分支和合并的冻结词表，分别比较“出错”和“不动”。
    cols = mx.arange(z.shape[1] - 1)[None, :]
    rest = mx.where(
        (cols == y[:, None]) | (cols == rival[:, None]), -float("inf"), z[:, :-1]
    )
    other = mx.max(rest, axis=1)
    idle = get(z, mx.maximum(rival, 0))
    ref = get(z, y)

    def pair(alt):
        return mx.logaddexp(mx.array(0.0), alt - ref + 0.5)

    active = rival >= 0
    penalty = mx.where(
        active, cost[0] * pair(idle) + cost[1] * pair(other), cost[2] * pair(other)
    )
    return mx.sum(
        weights[:, 0] * (positive + 0.12 * kl)
        + SCALE * weights[:, 1] * decision * penalty
    )


def setup(rows, cache):
    # train34.prepare 的 decision 已含上轮奖励差。只保留归一化的位置权重。
    tensors = [mx.concatenate(parts, axis=0) for parts in zip(*cache)]
    tensors[-1] = mx.where(tensors[-2] >= 0, tensors[-1] / 2.0, tensors[-1] / 2.5)
    mx.eval(tensors)
    groups = {
        g: [i for i, r in enumerate(rows) if r["split"] == "train" and r["group"] == g]
        for g in MASS
    }
    indices = []
    wt = []
    for i, x in enumerate(cache):
        indices.append(list(range(len(wt), len(wt) + len(x[0]))))
        wt.extend([[1.0 / len(x[0]), 1.0]] * len(x[0]))
    weight = mx.array(wt)
    flat = [j for i, x in enumerate(rows) if x["split"] == "train" for j in indices[i]]
    # 在所有配置中固定组内权重，隔离奖励的变化。
    masses = {
        i: MASS[g] * 32 / len(group) for g, group in groups.items() for i in group
    }
    weight = (
        weight
        * mx.array([masses.get(i, 0.0) for i in range(len(rows)) for _ in indices[i]])[
            :, None
        ]
    )
    mx.eval(weight)
    dev = {}
    for g in MASS:
        for active in (True, False):
            ii = [
                i
                for i, r in enumerate(rows)
                if r["split"] == "valid" and r["group"] == g and r["active"] == active
            ]
            if ii:
                selector = mx.array([j for i in ii for j in indices[i]])
                dev[g + ("_act" if active else "_wait")] = [
                    x[selector] for x in tensors
                ]
    mx.eval(list(dev.values()))
    rng = random.Random(SEED)
    batches = []
    for _ in range(EPOCHS):
        for gs in groups.values():
            rng.shuffle(gs)
        epoch = [
            [j for group in groups.values() for i in group[k::32] for j in indices[i]]
            for k in range(32)
        ]
        assert sorted(itertools.chain(*epoch)) == sorted(flat)
        batches.append([mx.array(x) for x in epoch])
    mx.eval(batches)
    return tensors + [weight], batches, dev


def validate(ab, dev):
    out = {}
    for name, (h, b, y, offset, rival, d) in dev.items():
        z = logits(ab, h, b)
        ce = nn.losses.cross_entropy(z, y, reduction="none") + offset
        out[name] = 0.4 * ce.mean() + 0.6 * (ce * d).sum() / d.sum()
    mx.eval(out)
    parts = {k: round(x.item(), 7) for k, x in out.items()}
    active = [x for k, x in parts.items() if k.endswith("_act")]
    wait = [x for k, x in parts.items() if k.endswith("_wait")]
    return 0.65 * sum(active) / len(active) + 0.35 * sum(wait) / len(wait), parts


def train(tag, cost, ids, shape, pool, batches, dev, seed=SEED):
    mx.random.seed(seed)
    ab = {"A": mx.random.normal((shape[1], 16)) * 0.009, "B": mx.zeros((16, len(ids)))}
    opt = Adam(learning_rate=0.00019)
    step = mx.value_and_grad(loss)
    prices = mx.array(cost)
    history = []
    best = float("inf")
    for ep, batch in enumerate(batches, 1):
        guard()
        losses = []
        for sel in batch:
            lv, grad = step(ab, *(x[sel] for x in pool), prices)
            ab = opt.apply_gradients(grad, ab)
            mx.eval(ab, opt.state, lv)
            losses.append(lv.item())
        metric, devloss = validate(ab, dev)
        if not all(map(math.isfinite, losses + [metric])):
            raise ValueError("loss")
        record = dict(
            tag=tag,
            cost=cost,
            epoch=ep,
            seed=seed,
            train=sum(losses) / 32,
            metric=metric,
            dev=devloss,
            peak=mx.get_peak_memory() / 2**30,
        )
        history.append(record)
        if metric < best:
            best = metric
            choice = record
            selected = ab
    B = mx.zeros((16, shape[0]))
    B[:, mx.array(ids)] = selected["B"]
    file = HERE / (tag + ".safetensors")
    mx.save_safetensors(
        str(file), dict(A=selected["A"], B=B), metadata={"config": json.dumps(choice)}
    )
    data = dict(
        history=history,
        chosen=choice,
        sha=hashlib.sha256(file.read_bytes()).hexdigest(),
    )
    tmp = OUT / (tag + ".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(OUT / (tag + ".json"))
    print(
        tag,
        cost,
        choice["epoch"],
        round(choice["metric"], 5),
        round(history[-1]["peak"], 3),
        round(time.time()),
        flush=True,
    )
    return data


def main(repeats, second=False):
    os.umask(0o077)
    mx.set_cache_limit(220 * 2**20)
    mx.set_memory_limit(7 * 2**30)
    guard(True)
    OUT.mkdir(exist_ok=True)
    rows = json.loads((HERE / "manifest.json").read_text())
    assert Counter(r["split"] for r in rows) == {"train": 1116, "valid": 175}
    ids, shape, cache = base.prepare(rows)
    pool, batches, dev = setup(rows, cache)
    del cache
    mx.clear_cache()
    candidates = [(tag, cost, SEED) for tag, cost in (refine() if second else plans())]
    if repeats:
        candidates = [
            (tag + "s" + str(seed), dict([*plans(), *refine()])[tag], seed)
            for seed in [3561, 3593]
            for tag in repeats
        ]
    for tag, cost, seed in candidates:
        meta = OUT / (tag + ".json")
        if meta.exists():
            saved = json.loads(meta.read_text())
            if (
                saved["sha"]
                != hashlib.sha256(
                    (HERE / (tag + ".safetensors")).read_bytes()
                ).hexdigest()
                or tuple(saved["chosen"]["cost"]) != cost
            ):
                raise ValueError("checkpoint")
            continue
        train(tag, cost, ids, shape, pool, batches, dev, seed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--repeats", nargs="+", choices=list(dict([*plans(), *refine()]))
    )
    parser.add_argument("--refine", action="store_true")
    a = parser.parse_args()
    main(a.repeats, a.refine)
