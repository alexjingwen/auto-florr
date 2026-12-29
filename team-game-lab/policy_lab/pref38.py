"""双前缀 SFT 和直接偏好优化对照。仅使用训练与开发缓存，CPU 两线程。"""

from __future__ import annotations

import os

if __name__ == "__main__":
    for key in (
        "VECLIB_MAXIMUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "OMP_NUM_THREADS",
        "MKL_NUM_THREADS",
    ):
        os.environ[key] = "2"

import argparse
import hashlib
import json
import resource
import time
from collections import Counter
from functools import lru_cache

import numpy as np

from env38 import ARTIFACTS, D

# isort: split
import option37 as opt

WAIT = opt.render(opt.WAIT, (0, 0))
SEED = 380571
SFT_EPOCHS = 48
DPO_EPOCHS = 24
BETA = 0.5
SFT_LR = 0.00008
DPO_LR = 0.000002
WAIT_WEIGHT = 5.0
THRESHOLDS = (0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70)
FILES = {"sft": D / "pref_sft.npz", "dpo": D / "pref_dpo.npz"}


@lru_cache(maxsize=2)
def load(tag):
    with np.load(FILES[tag], allow_pickle=False) as data:
        return {k: data[k] for k in data.files}


def infer(tag, h01):
    if np.shape(h01) != (2, 4096):
        return WAIT
    value = np.asarray(h01, dtype=np.float32)
    if not np.all(np.isfinite(value)) or not np.any(value):
        return WAIT
    m = load(tag)
    x = opt.transform(value, m["mean"], m["scale"])[0]
    p = opt.softmax(x @ m["w"])
    a = int(np.argmax(p))
    if not p[a] >= float(m["minimum"]):
        return WAIT
    delta = (0, 0)
    if a in (1, 2):
        delta = (x @ m["spatial"])[2 * a - 2 : 2 * a]
        if not np.isfinite(delta).all() or np.max(np.abs(delta)) > 10000:
            return WAIT
    return opt.render(str(m["classes"][a]), delta)


def predict(h01, goal):
    """原生协议动作。目标已经在图文前缀中编码。"""
    return infer("dpo", h01)


def predict_sft(h01, goal):
    return infer("sft", h01)


def pairs(z, y):
    # 冻结参考策略中得分最高的两个错误选项，再加等待或第三个错误动作。
    rank = z.copy()
    rank[np.arange(len(y)), y] = -np.inf
    reject = np.argsort(-rank, axis=1, kind="stable")[:, :3].copy()
    force = (y != 0) & (reject[:, :2] != 0).all(axis=1)
    reject[force, 2] = 0
    if np.any(reject == y[:, None]) or np.any(
        np.diff(np.sort(reject, axis=1), axis=1) == 0
    ):
        raise ValueError("invalid preference pair")
    return reject


def dpo(z, ref, y, reject, weights):
    # 同一条件下类别概率的对数比等于 logits 差。固定参考，不对参考求导。
    ii = np.arange(len(y))[:, None]
    margin = (z[ii, y[:, None]] - z[ii, reject]) - (
        ref[ii, y[:, None]] - ref[ii, reject]
    )
    scaled = BETA * margin
    norm = weights[:, None] / (len(y) * reject.shape[1])
    loss = np.sum(norm * np.logaddexp(0.0, -scaled))
    derivative = -norm * BETA * np.exp(-np.logaddexp(0.0, scaled))
    g = np.zeros_like(z)
    g[np.arange(len(y)), y] = derivative.sum(axis=1)
    np.add.at(g, (ii, reject), -derivative)
    return float(loss), g


def check_gradient():
    r = np.random.default_rng(SEED)
    z = r.normal(size=(11, 7))
    ref = r.normal(size=z.shape)
    y = r.integers(0, z.shape[1], size=len(z))
    neg = pairs(ref, y)
    args = (ref, y, neg, r.uniform(0.5, 2, len(y)))
    eps = 1e-5
    u = r.normal(size=z.shape)
    num = (dpo(z + eps * u, *args)[0] - dpo(z - eps * u, *args)[0]) / (2 * eps)
    err = abs(num - float((u * dpo(z, *args)[1]).sum()))
    assert err < 1e-7
    return err


def data():
    manifest = ARTIFACTS / "manifest.json"
    payload = manifest.read_bytes()
    rows = json.loads(payload)
    if Counter(r["split"] for r in rows) != {"train": 1116, "valid": 175}:
        raise ValueError("unexpected split")
    from lumine_protocol import parse_action

    tr = np.array([i for i, r in enumerate(rows) if r["split"] == "train"])
    val = np.array([i for i, r in enumerate(rows) if r["split"] == "valid"])
    if {rows[i]["sha256"] for i in tr} & {rows[i]["sha256"] for i in val}:
        raise ValueError("shared train and dev frame")
    h = np.stack([opt.frame_features(r) for r in rows])
    labels, xy = zip(*(opt.label(parse_action(r["action"])) for r in rows))
    classes = [opt.WAIT, opt.MOVE, opt.CLICK]
    classes += sorted({labels[i] for i in tr} - set(classes))
    y = np.array([classes.index(s) for s in labels])
    for r, k, d in zip(rows, labels, xy):
        if parse_action(opt.render(k, d)) != parse_action(r["action"]):
            raise ValueError("inconsistent action")
    return (
        h,
        y,
        np.array(xy, dtype=np.float32),
        tr,
        val,
        np.array(classes),
        hashlib.sha256(payload).hexdigest(),
    )


def measure(y, p, d, xy, threshold, lb):
    pred = p.argmax(axis=1)
    pred[p.max(axis=1) < threshold] = 0
    # 与实际序列化一致，零位移时还原等待/单击的类别。
    moving = (pred == 1) | (pred == 2)
    point = np.rint(xy.reshape(-1, 2, 2)[np.arange(len(pred)), (pred == 2).astype(int)])
    point[~moving] = 0
    empty = ~point.any(axis=1)
    pred[(pred == 1) & empty] = 0
    pred[(pred == 2) & empty] = int(lb)
    match = pred == y
    spatial = (y == 1) | (y == 2)
    dist = np.linalg.norm(point - d, axis=1)
    full = match & (dist <= 20)
    missed = (y != 0) & (pred == 0)
    false = (y == 0) & (pred != 0)
    rates = np.bincount(y, weights=match.astype(float)) / np.bincount(y)
    # 兼顾每个动作类别和总体，惩罚误动。评估位移时另列完整动作和容差。
    utility = (
        0.5 * rates.mean() + 0.5 * match.mean() - 0.25 * false.sum() / (y == 0).sum()
    )
    return {
        "n": len(y),
        "utility": float(utility),
        "macro_recall": float(rates.mean()),
        "class_ok": int(match.sum()),
        "exact": int((match & (dist == 0)).sum()),
        "within20": int(full.sum()),
        "spatial20": int((spatial & full).sum()),
        "spatial_class": int((spatial & match).sum()),
        "idle_required": int(missed.sum()),
        "stationary_ok": int((match & ~spatial & (y != 0)).sum()),
        "wait_ok": int((match & (y == 0)).sum()),
        "false_active": int(false.sum()),
        "cutoff": float(threshold),
        "nll": float(-opt.log(p[np.arange(len(y)), y]).mean()),
    }


def train():
    tic = time.monotonic()
    report = {
        "seed": SEED,
        "beta": BETA,
        "sft_lr": SFT_LR,
        "dpo_lr": DPO_LR,
        "thresholds": THRESHOLDS,
        "gradient_error": check_gradient(),
    }
    h, y, xy, tr, va, classes, manifest = data()
    report["manifest_sha256"] = manifest
    lb = np.flatnonzero(classes == "LB/////")[0]
    report["classes"] = classes.tolist()
    report["counts"] = {
        k: np.bincount(y[j]).tolist() for k, j in (("train", tr), ("valid", va))
    }
    flat = h.reshape(len(y), -1)
    mean = flat[tr].mean(axis=0)
    scale = np.maximum(flat[tr].std(axis=0), 1e-6)
    x = opt.transform(flat, mean, scale)
    spatial = opt.ridge(x[tr], y[tr], xy[tr])
    delta = x @ spatial
    w = np.zeros((x.shape[1], len(classes)), dtype=np.float32)
    rng = np.random.default_rng(SEED)
    freq = np.bincount(y[tr])
    mass = np.sqrt(freq.max() / freq[y]).astype(np.float32)
    mass /= mass[tr].mean()
    cuts = THRESHOLDS
    with (D / "pref_history.jsonl").open("w") as log:
        for tag, num_epochs, lr in (
            ("sft", SFT_EPOCHS, SFT_LR),
            ("dpo", DPO_EPOCHS, DPO_LR),
        ):
            state = (np.zeros_like(w), np.zeros_like(w), np.zeros(1, dtype=np.int64))
            best = None
            if tag == "dpo":
                # 优劣对只来自训练集合。开发集不构造训练负例。
                ref = x[tr] @ w
                rejects = pairs(ref, y[tr])
                mass[tr] *= np.where(y[tr] == 0, WAIT_WEIGHT, 1.0)
                report["wait_weight"] = WAIT_WEIGHT
                report["pairs"] = int(rejects.size)
                report["rejected_wait"] = int((rejects == 0).sum())
            for epoch in range(1, num_epochs + 1):
                losses = []
                for b in np.array_split(rng.permutation(len(tr)), 9):
                    j = tr[b]
                    z = x[j] @ w
                    if tag == "sft":
                        g = opt.softmax(z)
                        ii = np.arange(len(j))
                        loss = -np.mean(opt.log(g[ii, y[j]]) * mass[j])
                        g[ii, y[j]] -= 1.0
                        g *= mass[j, None] / len(j)
                    else:
                        loss, g = dpo(z, ref[b], y[j], rejects[b], mass[j])
                    losses.append(float(loss))
                    opt.step_adam(w, state, x[j].T @ g, lr)
                p = opt.softmax(x[va] @ w)
                tests = [measure(y[va], p, xy[va], delta[va], c, lb) for c in cuts]
                chosen = max(
                    tests, key=lambda a: (a["utility"], a["within20"], -a["cutoff"])
                )
                score = (chosen["utility"], chosen["within20"], -chosen["nll"])
                record = {
                    "stage": tag,
                    "epoch": epoch,
                    "train_loss": float(np.mean(losses)),
                    "valid": chosen,
                }
                print(json.dumps(record, allow_nan=False), file=log, flush=True)
                if best is None or score > best:
                    best = score
                    selected = w.copy()
                    report[tag] = record
            w = selected
            cut = report[tag]["valid"]["cutoff"]
            cuts = (cut,)
            report[tag]["train"] = measure(
                y[tr], opt.softmax(x[tr] @ w), xy[tr], delta[tr], cut, lb
            )
            file = FILES[tag]
            np.savez(
                file,
                w=w,
                spatial=spatial,
                mean=mean,
                scale=scale,
                classes=classes,
                minimum=cut,
            )
            report[tag]["sha256"] = hashlib.sha256(file.read_bytes()).hexdigest()
            print(tag, report[tag], flush=True)
    from lumine_protocol import parse_action

    load.cache_clear()
    paired = Counter()
    for i in va:
        exact = []
        for tag, fn in (("sft", predict_sft), ("dpo", predict)):
            pred = fn(h[i], "")
            actual = opt.label(parse_action(pred))
            exact.append(actual[0] == classes[y[i]] and actual[1] == tuple(xy[i]))
            if pred != fn(h[i], "ignored"):
                raise ValueError("unexpected text dependency")
        paired[tuple(exact)] += 1
    for i, tag in enumerate(("sft", "dpo")):
        if (
            sum(v for pair, v in paired.items() if pair[i])
            != report[tag]["valid"]["exact"]
        ):
            raise ValueError("serialized predictions diverged")
    report["paired_exact"] = {str(k): v for k, v in paired.items()}
    report["seconds"] = time.monotonic() - tic
    report["peak_mib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20
    (D / "pref_summary.json").write_text(json.dumps(report, indent=2, allow_nan=False))
    print(report["paired_exact"], report["seconds"], report["peak_mib"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--train", action="store_true")
    if cli.parse_args().train:
        train()
    else:
        print("gradient_error", check_gradient())
