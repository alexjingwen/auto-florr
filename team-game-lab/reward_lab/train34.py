"""在冻结的 Lumine2 视觉和语言层上训练动作输出层。"""

import json, random, math, os, time, argparse
from collections import Counter
from paths34 import HERE, ROOT, feature, guard
from regions import region_for
from reward import IDLE, decisions, reward
from transformers import AutoTokenizer
import mlx.core as mx
import mlx.nn as nn
from mlx.optimizers import Adam

MASS = {"arcade": 0.19, "instruction": 0.21, "menu": 0.35, "panel": 0.25}
FALSE_CLICK = IDLE.replace("<|action_sep|>", "<|action_sep|> LB", 1)


def encode(tok, raw):
    return tok.encode(raw + "<|im_end|>", add_special_tokens=False)


def prepare(rows):
    path = ROOT / "lumine2"
    tok = AutoTokenizer.from_pretrained(str(path), local_files_only=True)
    idle = encode(tok, IDLE)
    assert len(idle) == 14 and len(set(idle[6:12])) == 1
    # 分隔符可被比较，适配器永远不更新它们。
    ids = sorted(
        {
            t
            for r in rows
            if r["split"] == "train"
            for t in encode(tok, r["action"])
            if "<|" not in tok.decode([t])
        }
    )
    vocab = ids + [idle[6], idle[12]]
    mapping = {t: i for i, t in enumerate(vocab)}
    index = json.loads((path / "model.safetensors.index.json").read_text())[
        "weight_map"
    ]["lm_head.weight"]
    w = mx.load(str(path / index))["lm_head.weight"]
    shape = w.shape
    q = mx.quantize(w, group_size=64, bits=8)
    mx.eval(q)
    del w
    mx.clear_cache()
    sel = mx.array(vocab)
    cache = []
    for i, r in enumerate(rows):
        if i % 32 == 0:
            guard()
        file = feature(r)
        if not file.exists():
            raise ValueError("missing feature " + str(i))
        d = mx.load(str(file))
        h, y = d["h"], d["y"]
        target = encode(tok, r["action"])
        assert target == y.tolist() and h.shape[0] == len(target)
        other = IDLE if r["active"] else FALSE_CLICK
        region = region_for(r)
        gap = reward(r["action"], r["action"], region=region) - reward(r["action"], other, region=region)
        if gap <= 0:
            raise ValueError("bad pair")
        # 只用于同一前缀下的偏好对，避免把拒绝的空包当成示范。
        rival = [-1] * len(target)
        decision = [0.0] * len(target)
        points = decisions(target, idle, r["active"])
        for j, k in points:
            rival[j] = mapping[k] if k is not None else -1
            decision[j] = gap / len(points)
        z = mx.quantized_matmul(h, *q, transpose=True, group_size=64, bits=8).astype(
            mx.float32
        )
        kept = z[:, sel]
        ref = mx.take_along_axis(z, y[:, None], axis=-1)[:, 0]
        z[:, sel] = -float("inf")
        outside = mx.logsumexp(z, axis=-1, keepdims=True)
        b = mx.concatenate([kept, outside], axis=1)
        targets = mx.array([mapping.get(t, len(vocab)) for t in target])
        offset = get(b, targets) - ref
        vals = (
            h.astype(mx.float32),
            b,
            targets,
            offset,
            mx.array(rival),
            mx.array(decision),
        )
        mx.eval(vals)
        cache.append(vals)
        if i % 256 == 0:
            print("prepared", i, len(rows))
    return ids, shape, cache


def get(matrix, cols):
    return mx.take_along_axis(matrix, cols[:, None], axis=1)[:, 0]


def logits(ab, h, b):
    return b + mx.pad((h @ ab["A"]) @ ab["B"], [(0, 0), (0, 3)])


def objective(ab, h, b, y, offset, rival, decision, weights, coef):
    z = logits(ab, h, b)
    lp = nn.log_softmax(b, axis=1)
    lq = nn.log_softmax(z, axis=1)
    kl = (mx.exp(lp) * (lp - lq)).sum(axis=1)
    ce = -get(lq, y) + offset
    # 对等待取最强的非等待竞争词元。最后一列合并了未调整词表，不能算作单个动作。
    alternatives = mx.where(
        mx.arange(z.shape[1] - 1)[None, :] == y[:, None], -float("inf"), z[:, :-1]
    )
    bad = mx.where(
        rival >= 0, get(z, mx.maximum(rival, 0)), mx.max(alternatives, axis=1)
    )
    # 合法空动作在应出手时收益 -1；正确动作 +1。等待时将错误输入视为 -1.5。
    penalty = mx.logaddexp(mx.array(0.0), bad - get(z, y) + 0.8)
    return mx.sum(
        weights[:, 0] * (ce + 0.12 * kl) + coef * weights[:, 1] * decision * penalty
    )


def fit(rows, ids, shape, cache, tag, coef, epochs, lr, wait_mass=1.0):
    rng = random.Random(3407)
    mx.random.seed(3407)
    ab = {"A": mx.random.normal((shape[1], 16)) * 0.009, "B": mx.zeros((16, len(ids)))}
    opt = Adam(learning_rate=lr)
    step = mx.value_and_grad(objective)
    groups = {
        g: [i for i, r in enumerate(rows) if r["split"] == "train" and r["group"] == g]
        for g in MASS
    }
    assert min(map(len, groups.values())) >= 32
    # 在组内加权，按钮组的总权重保持不变。
    mass_by_id = {}
    for g, group in groups.items():
        factor = {i: 1.0 if rows[i]["active"] else wait_mass for i in group}
        mass_by_id.update(
            {i: MASS[g] * 32 * w / sum(factor.values()) for i, w in factor.items()}
        )
    valid = [i for i, r in enumerate(rows) if r["split"] == "valid"]
    print(
        "training", tag, coef, {g: len(v) for g, v in groups.items()}, "dev", len(valid)
    )
    best = math.inf

    def validate():
        # 开发集比较正确动作、空包及最强竞争词元。这里的损失不作为真实游戏成功率。
        parts = {}
        for g in MASS:
            for active in (False, True):
                ii = [
                    i
                    for i in valid
                    if rows[i]["group"] == g and rows[i]["active"] == active
                ]
                if not ii:
                    continue
                h, b, y, offset, rival, decision = [
                    mx.concatenate(x, axis=0) for x in zip(*(cache[i] for i in ii))
                ]
                z = logits(ab, h, b)
                ce = nn.losses.cross_entropy(z, y, reduction="none") + offset
                part = 0.55 * ce.mean() + 0.45 * (ce * decision).sum() / decision.sum()
                parts[g + ("_act" if active else "_wait")] = round(part.item(), 6)
        return parts

    initial = validate()
    print("initial", initial)
    with (HERE / (tag + ".jsonl")).open("w") as log:
        for e in range(1, epochs + 1):
            guard()
            for group in groups.values():
                rng.shuffle(group)
            losses = []
            for j in range(32):
                batch = [
                    (i, mass_by_id[i])
                    for g, group in groups.items()
                    for i in group[j::32]
                ]
                tensors = [
                    mx.concatenate(x, axis=0)
                    for x in zip(*(cache[i] for i, mass in batch))
                ]
                weights = mx.array(
                    [
                        [mass / len(cache[i][0]), mass]
                        for i, mass in batch
                        for _ in range(len(cache[i][0]))
                    ]
                )
                loss, grad = step(ab, *tensors, weights, coef)
                ab = opt.apply_gradients(grad, ab)
                mx.eval(ab, opt.state)
                losses.append(loss.item())
            dev = validate()
            metric = sum(dev.values()) / len(dev) + max(
                0.0, max(dev[k] - initial[k] for k in dev)
            )
            if not all(math.isfinite(x) for x in losses + [metric]):
                raise ArithmeticError("loss")
            stats = dict(
                tag=tag,
                epoch=e,
                training=sum(losses) / 32,
                dev=dev,
                metric=metric,
                peak_gib=mx.get_peak_memory() / 2**30,
                lr=lr,
                coef=coef,
                wait_mass=wait_mass,
            )
            print(json.dumps(stats), file=log, flush=True)
            print(
                tag,
                e,
                round(stats["training"], 4),
                round(metric, 4),
                round(stats["peak_gib"], 2),
            )
            if metric < best:
                full = mx.zeros((16, shape[0]))
                full[:, mx.array(ids)] = ab["B"]
                mx.save_safetensors(
                    str(HERE / (tag + ".safetensors")),
                    {"A": ab["A"], "B": full},
                    metadata={
                        "epoch": str(e),
                        "coef": str(coef),
                        "module": "language_model.lm_head",
                    },
                )
                best = metric


if __name__ == "__main__":
    os.umask(0o077)
    cli = argparse.ArgumentParser()
    cli.add_argument("--epochs", type=int, default=22)
    cli.add_argument("--cached-only", action="store_true")
    cli.add_argument("--balanced", action="store_true")
    args = cli.parse_args()
    mx.set_cache_limit(200 * 2**20)
    mx.set_memory_limit(7 * 2**30)
    guard(True)
    rows = json.loads((HERE / "manifest.json").read_text())
    if args.cached_only:
        rows = [r for r in rows if r["group"] in ("arcade", "menu")]
        MASS = {"arcade": 0.4, "menu": 0.6}
    else:
        for _ in range(250):
            guard()
            if all(feature(r).exists() for r in rows):
                break
            time.sleep(2)
    print("start", len(rows), Counter(r["split"] for r in rows))
    data = prepare(rows)
    if args.cached_only:
        fit(rows, *data, "pilot", 0.4, args.epochs, 0.00019)
    elif args.balanced:
        fit(rows, *data, "balanced", 0.085, args.epochs, 0.00019, wait_mass=4.0)
    else:
        fit(rows, *data, "reward", 0.42, args.epochs, 0.00019)
        fit(rows, *data, "control", 0.0, args.epochs, 0.00019)
