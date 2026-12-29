"""用前缀的两行隐藏状态训练单步动作策略。只读取 reward34 的训练和开发缓存。"""

import argparse
import hashlib
import json
import os
import resource
import sys
import time
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RUN = HERE / "run"
SOURCE = Path(os.environ.get("LUMINE_RUNS", HERE.parent))
ROOT = Path.home() / ".dsh/team-game"
SEP = "<|action_sep|>"
START = "<|action_start|>"
END = "<|action_end|>"
WAIT = "wait"
MOVE = "move"
CLICK = "move_click"
SEED = 370681
GROUP = 24
TEMP = 1.0
CLIP = 0.12
BETA = 0.60
PASSES = 3
SFT_LR = 0.00008
RL_LR = 0.00001
SFT_EPOCHS = 48
RL_EPOCHS = 16


def frame_features(row):
    # 保持原缓存键，但从不将路径、动作、划分或任何参考特征送入网络。
    name = (
        hashlib.sha256(
            (row["frame"] + row["goal"] + row["action"]).encode()
        ).hexdigest()
        + ".safetensors"
    )
    for base in (
        SOURCE / "native28",
        SOURCE / "scale28",
        SOURCE / "real28",
        ROOT / "training/autoresearch/ongoing",
        SOURCE / "reward34",
    ):
        f = base / "features" / name
        if not f.is_file():
            continue
        with f.open("rb") as stream:
            meta = json.loads(stream.read(int.from_bytes(stream.read(8), "little")))
            base_at = stream.tell()
            y, h = meta["y"], meta["h"]
            if (
                h["dtype"] != "BF16"
                or h["shape"] != [y["shape"][0], 4096]
                or y["dtype"] != "I32"
            ):
                raise ValueError("unexpected hidden format")
            stream.seek(base_at + y["data_offsets"][0])
            if int.from_bytes(stream.read(4), "little") != 248077:
                raise ValueError("nonconstant action prefix")
            stream.seek(base_at + h["data_offsets"][0])
            bits = np.frombuffer(stream.read(16384), dtype="<u2").astype("<u4")
            return (bits << 16).view("<f4").reshape(2, 4096)
    raise FileNotFoundError(name)


def label(action):
    dx, dy, wheel = (action["mouse"][k] for k in ("dx", "dy", "wheel"))
    keys = action["keys_33ms"]
    if wheel or len(keys) != 6:
        raise ValueError("outside supported vocabulary")
    if dx or dy:
        if any(keys) and keys != [["LB"], [], [], [], [], []]:
            raise ValueError("unrecognised moving action")
        kind = CLICK if any(keys) else MOVE
    else:
        kind = "/".join(" ".join(part) for part in keys) if any(keys) else WAIT
    return kind, (dx, dy)


def render(kind, xy):
    dx = dy = 0
    pieces = [""] * 6
    if kind in (MOVE, CLICK):
        dx, dy = map(round, xy)
        if kind == CLICK:
            pieces[0] = "LB"
    elif kind != WAIT:
        pieces = kind.split("/")
    return (
        START
        + SEP.join([f"{dx} {dy} 0", *[" " + p if p else "" for p in pieces]])
        + END
    )


def transform(x, mean, scale):
    x = np.asarray(x, dtype=np.float32).reshape(-1, 8192)
    if not np.all(np.isfinite(x)):
        raise ValueError("invalid prefix")
    z = np.clip((x - mean) / scale, -5.0, 5.0)
    z /= np.sqrt(np.mean(z * z, axis=1, keepdims=True) + 1e-6)
    return np.column_stack((z, np.ones(len(z), dtype=np.float32)))


def ridge(x, y, d):
    # 只从训练集学习相对位移。两个输出分别对应移鼠和移鼠后单击。
    w = np.zeros((x.shape[1], 4), np.float32)
    for k in (1, 2):
        xx = x[y == k]
        gram = xx @ xx.T
        gram.flat[:: len(xx) + 1] += 0.15 * x.shape[1]
        w[:, 2 * k - 2 : 2 * k] = xx.T @ np.linalg.solve(gram, d[y == k])
    return w


@lru_cache(maxsize=2)
def load(name):
    with np.load(RUN / ("option_" + name + ".npz"), allow_pickle=False) as src:
        return {k: src[k] for k in src.files}


def predict(h01):
    """仅接收 [2,4096] 浮点数组，返回两个冻结策略的完整协议字符串。"""
    if np.shape(h01) != (2, 4096):
        raise ValueError("expected h[0],h[1] of shape [2,4096]")
    result = {}
    for name, file in (("sft", "sft"), ("option", "grpo")):
        m = load(file)
        z = transform(h01, m["mean"], m["scale"])[0]
        k = int(np.argmax(z @ m["policy"]))
        xy = (z @ m["spatial"])[2 * k - 2 : 2 * k] if k in (1, 2) else (0, 0)
        result[name] = render(str(m["classes"][k]), xy)
    return result


def softmax(logits):
    exp = np.exp(logits - logits.max(axis=-1, keepdims=True))
    return exp / exp.sum(axis=-1, keepdims=True)


def log(p):
    return np.log(np.maximum(p, 1e-30))


def step_adam(w, state, grad, lr):
    m, v, t = state
    t += 1
    m *= 0.9
    m += 0.1 * grad
    v *= 0.999
    v += 0.001 * grad**2
    w -= lr * (m / (1 - 0.9**t)) / (np.sqrt(v / (1 - 0.999**t)) + 1e-8)


def payoff(y, sampled):
    # 离线标签判别的是完整动作类别，空间类的位移好坏另计。
    return np.where(
        sampled == y, 1.0, np.where(y == 0, -1.25, np.where(sampled == 0, -0.75, -1.0))
    ).astype(np.float32)


def policy_gradient(z, ref, prev, picked, adv):
    # 计算最小化负 clipped surrogate + KL(pi || pi_ref) 的精确 logits 梯度。
    prob = softmax(z / TEMP)
    idx = np.arange(len(prob))[:, None]
    ratio = prob[idx, picked] / prev[idx, picked]
    clipped = ((adv > 0) & (ratio > 1 + CLIP)) | ((adv < 0) & (ratio < 1 - CLIP))
    factor = np.where(clipped, 0.0, ratio * adv) / picked.shape[1]
    grad = prob * factor.sum(axis=1, keepdims=True)
    np.add.at(grad, (idx, picked), -factor)
    diff = log(prob) - log(ref)
    kl = (prob * diff).sum(axis=1, keepdims=True)
    grad += BETA * prob * (diff - kl)
    surrogate = np.minimum(ratio * adv, np.clip(ratio, 1 - CLIP, 1 + CLIP) * adv)
    return (
        grad / (len(prob) * TEMP),
        float(-surrogate.mean() + BETA * kl.mean()),
        float(kl.mean()),
        float(clipped.mean()),
    )


def check_gradient():
    rng = np.random.default_rng(430)
    z = rng.normal(size=(4, 6))
    prev = softmax(rng.normal(size=z.shape))
    ref = softmax(rng.normal(size=z.shape))
    a = rng.integers(0, 6, (4, GROUP))
    adv = rng.normal(size=a.shape)
    direction = rng.normal(size=z.shape)
    args = (ref, prev, a, adv)
    grad = policy_gradient(z, *args)[0]
    eps = 1e-5
    numerical = (
        policy_gradient(z + eps * direction, *args)[1]
        - policy_gradient(z - eps * direction, *args)[1]
    ) / (2 * eps)
    np.testing.assert_allclose(numerical, (grad * direction).sum(), atol=1e-6)
    return float(abs(numerical - (grad * direction).sum()))


def evaluate(y, preds, d, xy):
    spatial = (y == 1) | (y == 2)
    points = np.rint(xy.reshape(-1, 2, 2)[np.arange(len(y)), (preds == 2).astype(int)])
    err = np.linalg.norm(points - d, axis=1)
    exact = y == preds
    ok = exact & (~spatial | (err <= 20))
    return {
        "n": len(y),
        "class_ok": int(exact.sum()),
        "wait": int((y == 0).sum()),
        "wait_ok": int(((y == 0) & exact).sum()),
        "false_activation": int(((y == 0) & ~exact).sum()),
        "idle_required": int(((preds == 0) & (y != 0)).sum()),
        "nonspatial_act": int(((y != 0) & ~spatial).sum()),
        "nonspatial_act_ok": int(((y != 0) & ~spatial & exact).sum()),
        "spatial": int(spatial.sum()),
        "spatial_class_ok": int((spatial & exact).sum()),
        "spatial_within20": int((spatial & ok).sum()),
        "correct_within20": int(ok.sum()),
        "exact_packet": int((exact & (~spatial | (err == 0))).sum()),
    }


def fit():
    start = time.monotonic()
    os.umask(0o077)
    RUN.mkdir(exist_ok=True)
    for root in (HERE.parent, HERE.parents[1] / "AutoPlay", ROOT / "app"):
        if (root / "lumine_protocol.py").is_file():
            sys.path.insert(0, str(root))
            break
    from lumine_protocol import parse_action

    rows = json.loads((SOURCE / "reward34/manifest.json").read_bytes())
    if Counter(r["split"] for r in rows) != {"train": 1116, "valid": 175}:
        raise ValueError("different split")
    features = np.stack([frame_features(r) for r in rows])
    tr = np.array([i for i, r in enumerate(rows) if r["split"] == "train"])
    va = np.array([i for i, r in enumerate(rows) if r["split"] == "valid"])
    if {rows[i]["sha256"] for i in tr} & {rows[i]["sha256"] for i in va}:
        raise ValueError("shared train and dev frame")
    labels, xy = zip(*(label(parse_action(r["action"])) for r in rows))
    classes = [WAIT, MOVE, CLICK] + sorted(
        {labels[i] for i in tr} - {WAIT, MOVE, CLICK}
    )
    y = np.array([classes.index(s) for s in labels])
    d = np.array(xy, dtype=np.float32)
    for r, kind, point in zip(rows, labels, xy):
        if parse_action(render(kind, point)) != parse_action(r["action"]):
            raise ValueError("label round trip")
    raw = features.reshape(-1, 8192)
    mean = raw[tr].mean(axis=0)
    scale = np.maximum(raw[tr].std(axis=0), 1e-6)
    x = transform(features, mean, scale)
    spatial = ridge(x[tr], y[tr], d[tr])
    coords = x @ spatial
    groups = np.array([r["group"] for r in rows])
    valid_groups = sorted(set(groups[va]))
    threshold = check_gradient()
    summary = {
        "seed": SEED,
        "classes": classes,
        "gradient_error": threshold,
        "params": {
            "group": GROUP,
            "temperature": TEMP,
            "clip": CLIP,
            "kl": BETA,
            "passes": PASSES,
            "sft_epochs": SFT_EPOCHS,
            "grpo_epochs": RL_EPOCHS,
            "lr_sft": SFT_LR,
            "lr_grpo": RL_LR,
        },
        "split": {
            s: dict(Counter(labels[i] for i in ix))
            for s, ix in (("train", tr), ("valid", va))
        },
    }
    rng = np.random.default_rng(SEED)
    policy = np.zeros((x.shape[1], len(classes)), dtype=np.float32)
    # 训练按类别频率的反平方根加权，限制少数类梯度上限。
    freqs = np.bincount(y[tr], minlength=len(classes))
    mass = np.sqrt(freqs.max() / freqs[y])
    mass /= mass[tr].mean()
    mass = mass.astype(np.float32)
    with (RUN / "option_history.jsonl").open("w") as out:
        for phase, epochs in (("sft", SFT_EPOCHS), ("grpo", RL_EPOCHS)):
            state = (
                np.zeros_like(policy),
                np.zeros_like(policy),
                np.zeros(1, dtype=np.int64),
            )
            best = None
            ref = softmax((x @ policy) / TEMP)
            for epoch in range(1, epochs + 1):
                trace = []
                scores = []
                for b in np.array_split(rng.permutation(tr), 9):
                    xb = x[b]
                    if phase == "sft":
                        prob = softmax(xb @ policy)
                        prob[np.arange(len(b)), y[b]] -= 1
                        step_adam(
                            policy,
                            state,
                            xb.T @ (prob * mass[b, None]) / len(b),
                            SFT_LR,
                        )
                    else:
                        old = softmax((xb @ policy) / TEMP)
                        cdf = np.cumsum(old, axis=1)
                        cdf[:, -1] = 1.0
                        u = rng.random((len(b), GROUP))
                        choices = (u[:, :, None] >= cdf[:, None, :]).sum(axis=2)
                        rewards = payoff(y[b, None], choices)
                        dev = rewards.std(axis=1, keepdims=True)
                        adv = (
                            rewards - rewards.mean(axis=1, keepdims=True)
                        ) / np.maximum(dev, 1e-6)
                        scores.append((rewards.mean(), (dev > 0).mean()))
                        for _ in range(PASSES):
                            g, loss, kl, clipped = policy_gradient(
                                xb @ policy, ref[b], old, choices, adv
                            )
                            step_adam(policy, state, xb.T @ (g * mass[b, None]), RL_LR)
                            trace.append((loss, kl, clipped))
                prob = softmax(x @ policy)
                preds = prob.argmax(axis=1)
                stats = {}
                for name, ids in (("train", tr), ("valid", va)):
                    stats[name] = evaluate(y[ids], preds[ids], d[ids], coords[ids])
                    stats[name]["nll"] = float(-log(prob[ids, y[ids]]).mean())
                parts = {}
                for group in valid_groups:
                    j = va[groups[va] == group]
                    parts[group] = evaluate(y[j], preds[j], d[j], coords[j])
                # 两阶段用相同的开发集分组类别收益，平分时选择交叉熵较低者。
                quality = float(
                    np.mean(
                        [
                            payoff(y[j], preds[j]).mean()
                            for group in valid_groups
                            for j in [va[groups[va] == group]]
                        ]
                    )
                )
                rec = dict(
                    phase=phase,
                    epoch=epoch,
                    macro_reward=quality,
                    groups=parts,
                    **stats,
                )
                if trace:
                    loss, kl, clipped = np.mean(trace, axis=0).tolist()
                    reward, active = np.mean(scores, axis=0).tolist()
                    rec.update(
                        loss=loss,
                        ref_kl=kl,
                        clipped=clipped,
                        group_reward=reward,
                        nonconstant=active,
                    )
                print(json.dumps(rec), file=out, flush=True)
                merit = (quality, -stats["valid"]["nll"])
                if best is None or merit > best:
                    best = merit
                    fixed = policy.copy()
                    summary[phase] = rec
            policy = fixed.copy()
            file = RUN / ("option_" + phase + ".npz")
            np.savez(
                file,
                policy=policy,
                mean=mean,
                scale=scale,
                spatial=spatial,
                classes=np.array(classes),
            )
            summary[phase]["sha256"] = hashlib.sha256(file.read_bytes()).hexdigest()
            print(phase, summary[phase], flush=True)
    load.cache_clear()
    # 从磁盘重新加载，接口输出逐条与批量推理核对。
    for name, key in (("sft", "sft"), ("grpo", "option")):
        m = load(name)
        pred = (x[va] @ m["policy"]).argmax(axis=1)
        for i, k in zip(va, pred):
            out = predict(features[i])[key]
            point = coords[i, 2 * k - 2 : 2 * k] if k in (1, 2) else (0, 0)
            if render(classes[k], point) != out:
                raise ValueError("predict mismatch")
            parse_action(out)
    summary.update(
        seconds=time.monotonic() - start,
        peak_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20,
    )
    (RUN / "option_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2)
    )
    print("verified", len(va), summary["seconds"], summary["peak_mib"], flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--fit", action="store_true")
    if cli.parse_args().fit:
        fit()
    else:
        print("gradient_error", check_gradient())
