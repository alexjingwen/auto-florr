"""双核检索模仿。只依赖训练缓存，不载入 Lumine2 主干。"""

import os

if __name__ == "__main__":
    for key in (
        "VECLIB_MAXIMUM_THREADS",
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "BLIS_NUM_THREADS",
    ):
        os.environ[key] = "2"

from collections import Counter
from functools import lru_cache
import json
import re
import unicodedata

import numpy as np

from env38 import D, SOURCE
from option37 import frame_features, label, render, WAIT, MOVE, CLICK
from lumine_protocol import parse_action


WEIGHTS = D / "retrieve38.npz"
IDLE = render(WAIT, (0, 0))


def grams(goal):
    # All features are general character n-grams; no task or key lexicon.
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", goal).casefold())
    return Counter(text[i : i + n] for n in (1, 2, 3) for i in range(len(text) - n + 1))


def normalize(a):
    return a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-8)


def text_features(goals, vocab, idf):
    index = {x: i for i, x in enumerate(vocab)}
    x = np.zeros((len(goals), len(vocab)), np.float32)
    for row, goal in enumerate(goals):
        for token, count in grams(goal).items():
            if token in index:
                x[row, index[token]] = 1 + np.log(count)
    return normalize(x * idf)


def hidden_features(raw, mean, scale):
    x = np.asarray(raw, np.float32).reshape(-1, 2, 4096)
    return normalize(np.clip((x - mean) / scale, -5, 5)).reshape(-1, 8192)


def visual_kernel(x, bank):
    sim = np.clip((x @ bank.T) * 0.5, -1, 1)
    return 0.4 * sim + 0.6 * sim * sim


def mix(visual, text, weight):
    return (1 - weight) * visual + weight * text


def choose(scores, threshold):
    best = scores.argmax(axis=1)
    top = np.partition(scores, -2, axis=1)[:, -2:]
    uncertain = (top[:, 1] < 0.12) | (top[:, 1] - top[:, 0] < threshold)
    best[uncertain] = 0
    return best


def spatial_fit(gram, y, d):
    # Relative movement only. Each movement class has its own regressors.
    coefficients = np.zeros((len(y), 4), np.float32)
    for kind in (1, 2):
        subset = y == kind
        local = gram[subset][:, subset].copy()
        local.flat[:: len(local) + 1] += 0.15
        coefficients[subset, 2 * kind - 2 : 2 * kind] = np.linalg.solve(
            local, d[subset]
        )
    return coefficients


def emit(kind, offset):
    if kind in (1, 2):
        point = np.rint(offset[2 * kind - 2 : 2 * kind])
        if not np.all(np.isfinite(point)) or np.any(np.abs(point) > 10000):
            return IDLE
        return render((WAIT, MOVE, CLICK)[kind], point)
    return None


@lru_cache(maxsize=1)
def _load():
    with np.load(WEIGHTS, allow_pickle=False) as src:
        return {key: src[key] for key in src.files}


def predict(h01, goal):
    """两行图文前缀和纯文字指令输入，输出合法六段动作或等待。"""
    if not isinstance(goal, str) or not goal.strip():
        return IDLE
    x = np.asarray(h01, np.float32)
    if x.shape != (2, 4096) or not np.isfinite(x).all():
        return IDLE
    m = _load()
    h = hidden_features(x, m["mean"], m["scale"])
    v = visual_kernel(h, m["bank"])
    t = text_features([goal], m["vocab"], m["idf"]) @ m["text"].T
    scores = mix(v, t, float(m["weight"])) @ m["alpha"]
    kind = int(choose(scores, float(m["threshold"]))[0])
    if kind in (1, 2):
        return emit(kind, (v @ m["spatial"])[0])
    return render(str(m["classes"][kind]), (0, 0))


def evaluate(y, pred, target, offsets):
    static = y >= 3
    movement = (y == 1) | (y == 2)
    accepted = y == pred
    strict = accepted.copy()
    for k in (1, 2):
        idx = y == k
        err = offsets[idx, 2 * k - 2 : 2 * k] - target[idx]
        strict[idx] &= np.sum(err * err, axis=1) <= 20**2
    waiting = y == 0
    accuracy = lambda mask: float(accepted[mask].mean())
    # Choose for non-spatial decisions while retaining separate abstention coverage.
    score = (
        0.50 * accuracy(static) + 0.30 * accuracy(waiting) + 0.20 * accuracy(movement)
    )
    return dict(
        score=round(score, 7),
        static=int(accepted[static].sum()),
        wait=int(accepted[waiting].sum()),
        spatial_class=int(accepted[movement].sum()),
        spatial_hit=int(strict[movement].sum()),
        total_class=int(accepted.sum()),
        total_hit=int(strict.sum()),
        missed_action=int(((pred == 0) & ~waiting).sum()),
    )


def train():
    rows = json.loads((SOURCE / "reward34/manifest.json").read_bytes())
    if not rows or any(r["split"] not in ("train", "valid") for r in rows):
        raise ValueError("Unexpected split")
    train_rows, valid_rows = (
        [r for r in rows if r["split"] == s] for s in ("train", "valid")
    )
    if {r["sha256"] for r in train_rows} & {r["sha256"] for r in valid_rows}:
        raise ValueError("Training/validation image overlap")
    rows = train_rows + valid_rows
    n = len(train_rows)
    goals = [r["goal"] for r in rows]
    kinds, displacements = zip(*(label(parse_action(r["action"])) for r in rows))
    classes = [WAIT, MOVE, CLICK] + sorted(set(kinds[:n]) - {WAIT, MOVE, CLICK})
    y = np.array([classes.index(s) for s in kinds])
    d = np.asarray(displacements, np.float32)
    raw = np.stack([frame_features(r) for r in rows])
    if not np.isfinite(raw).all():
        raise ValueError("Invalid cached prefix")
    mean = raw[:n].mean(axis=0)
    scale = np.maximum(raw[:n].std(axis=0), 1e-6)
    h = hidden_features(raw, mean, scale)
    del raw
    df = Counter(tok for goal in goals[:n] for tok in grams(goal))
    vocab = sorted(df)
    idf = np.array([1 + np.log((n + 1) / (df[tok] + 1)) for tok in vocab], np.float32)
    t = text_features(goals, vocab, idf)
    v_kernel = visual_kernel(h, h[:n])
    t_kernel = t @ t[:n].T
    spatial = spatial_fit(v_kernel[:n], y[:n], d[:n])
    offsets = v_kernel[n:] @ spatial
    targets = np.eye(len(classes), dtype=np.float32)[y[:n]]
    best = None
    print(
        "train",
        n,
        "valid",
        len(y) - n,
        "classes",
        len(classes),
        "goals",
        len(set(goals[:n])),
        "valid by class",
        Counter(kinds[n:]),
        flush=True,
    )
    for weight in (0.25, 0.5, 0.75):
        k = mix(v_kernel, t_kernel, weight)
        for reg in (0.05, 0.25, 1.0):
            gram = k[:n].copy()
            gram.flat[:: n + 1] += reg
            alpha = np.linalg.solve(gram, targets)
            scores = k[n:] @ alpha
            for margin in (0.025, 0.08, 0.15):
                pred = choose(scores, margin)
                result = evaluate(y[n:], pred, d[n:], offsets)
                rank = (result["score"], result["total_hit"], -result["missed_action"])
                if best is None or rank > best[0]:
                    best = rank, weight, reg, margin, alpha, pred, result
    _, weight, reg, margin, alpha, predictions, result = best
    np.savez(
        WEIGHTS,
        mean=mean,
        scale=scale,
        bank=h[:n],
        text=t[:n],
        vocab=vocab,
        idf=idf,
        classes=classes,
        alpha=alpha,
        spatial=spatial,
        weight=weight,
        reg=reg,
        threshold=margin,
    )
    _load.cache_clear()
    # Check the shipped one-sample path, including vocabulary and protocol serialization.
    for i, (row, kind) in enumerate(zip(valid_rows, predictions)):
        action = predict(frame_features(row), row["goal"])
        expected = (
            emit(kind, offsets[i]) if kind in (1, 2) else render(classes[kind], (0, 0))
        )
        if parse_action(action) != parse_action(expected):
            raise ValueError("Batched and single prediction disagree")
    print("selected", weight, reg, margin, result, "bytes", WEIGHTS.stat().st_size)


if __name__ == "__main__":
    train()
