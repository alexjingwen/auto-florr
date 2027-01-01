"""Chronological CPU-only imitation probe, never attached to the live actor."""

from __future__ import annotations

import os

for name in (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "MKL_NUM_THREADS",
):
    os.environ[name] = "1"
import argparse
import hashlib
import json
import math
import resource
import sys
import time
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

cv2.setNumThreads(1)

ROOT = Path(__file__).resolve().parents[3]
DIRS = ("tune50", "tune50/post", "tune51")


def parse(folder):
    events = [json.loads(line) for line in (folder / "events.jsonl").open() if line.strip()]
    frames = []
    current = None
    previous = None
    for event in events:
        t = event["t"]
        op = event["op"]
        if op == "frame" and event["role"] == "B":
            frames.append((t, event["file"], event["phase"]))
            continue
        if op == "battle":
            current = None
            if event["role"] != "B":
                continue
            src = event["file"]
            matching = [
                x for x in frames[-32:] if x[1] == src and x[2] == event["phase"] and x[0] <= t
            ]
            if not matching or not 0 < t - matching[-1][0] <= 10:
                continue
            start = matching[-1][0]
            alternatives = [
                x for x in frames[-32:] if x[2] == event["phase"] and start <= x[0] <= t
            ]
            current = dict(
                src=src,
                source=start,
                battle=t,
                phase=event["phase"],
                latest=alternatives[-1][0],
                sent=False,
            )
            continue
        if not current:
            continue
        if op == "radial":
            if not event.get("selected") or not event.get("raw") or "model" in current:
                current = None
                continue
            raw = event["raw"]
            dx, dy = raw["dx"], raw["dy"]
            direction = (
                0 if not (dx or dy) else 1 + round(math.atan2(dy, dx) * 8 / math.pi - 0.5) % 16
            )
            keys = sorted(set(k for row in raw["keys"] for k in row))
            if len(keys) > 1 or raw.get("wheel"):
                current = None
                continue
            current.update(model=t, direction=direction, button=bool(keys))
        if op == "send" and "model" in current:
            current["sent"] = event.get("receipts", {}).get("B", {}).get("sent") is True
        if op != "acted" or event.get("role") != "B":
            continue
        if (
            "model" in current
            and current["battle"] < current["model"] <= t
            and t - current["battle"] <= 10
            and event["phase"] == current["phase"]
        ):
            current["finish"] = t
            if (
                previous
                and previous["phase"] == current["phase"]
                and 0 < current["source"] - previous["finish"] <= 5
            ):
                lag = previous["finish"] - previous["battle"]
                target = current["source"] - lag
                # Replay a measured, preceding processing + delivery lag, never
                # substitute a future image or an action/reward for the student's input.
                past = [
                    x
                    for x in frames[-48:]
                    if x[2] == current["phase"]
                    and 0 <= target - x[0] <= 1.5
                    and x[0] >= previous["source"]
                ]
                if past:
                    current.update(older=past[-1][1], lag=current["source"] - past[-1][0])
            yield current
            previous = current
        current = None


def quantiles(vals):
    if not vals:
        return []
    return np.round(np.percentile(vals, [50, 95]), 3).tolist()


def timing(rows):
    return dict(
        rows=len(rows),
        sent=sum(r["sent"] for r in rows),
        source_to_battle=quantiles([r["battle"] - r["source"] for r in rows]),
        battle_to_radial=quantiles([r["model"] - r["battle"] for r in rows]),
        radial_to_acted=quantiles([r["finish"] - r["model"] for r in rows]),
        source_age_at_radial=quantiles([r["model"] - r["source"] for r in rows]),
        latest_available_age_at_radial=quantiles([r["model"] - r["latest"] for r in rows]),
        has_newer=sum(r["latest"] > r["source"] for r in rows),
        source_2s_deadline=sum(r["model"] - r["source"] <= 2 for r in rows),
        latest_2s_deadline=sum(r["model"] - r["latest"] <= 2 for r in rows),
    )


def features(folder, name):
    if Path(name).name != name:
        raise ValueError("frame name")
    b = (folder / "frames" / name).read_bytes()
    if name != hashlib.sha256(b).hexdigest()[:20] + ".png":
        raise ValueError("frame digest")
    image = cv2.imdecode(np.frombuffer(b, dtype=np.uint8), cv2.IMREAD_REDUCED_COLOR_4)
    h, w = image.shape[:2]
    region = image[h // 6 : 5 * h // 6, w // 8 : 7 * w // 8]
    small = cv2.resize(region, (12, 8), interpolation=cv2.INTER_AREA)
    return small.flatten().astype("float32") / 255.0


def score(truth, guess):
    exact = np.all(truth == guess, axis=1)
    direction = truth[:, 0] == guess[:, 0]
    button = truth[:, 1] == guess[:, 1]
    macro = np.mean([direction[truth[:, 0] == v].mean() for v in set(truth[:, 0])])
    return dict(
        direction=int(direction.sum()),
        macro_direction=round(float(macro), 4),
        button=int(button.sum()),
        joint=int(exact.sum()),
        n=len(truth),
    )


def experiment(folder, rows):
    # The final archive uses one teacher phase. Split by time; do not allow
    # either the recent frame or its delayed partner to cross partition borders.
    eligible = [r for r in rows if r["phase"] == "engage" and r.get("older")]
    n = len(eligible)
    if n < 40:
        return {"eligible": n, "why": "insufficient"}
    used = set()
    parts = []
    t = time.perf_counter()
    for data in (eligible[: 3 * n // 5], eligible[3 * n // 5 : 4 * n // 5], eligible[4 * n // 5 :]):
        keep = [r for r in data if not {r["src"], r["older"]} & used]
        used.update(name for r in keep for name in (r["src"], r["older"]))
        now = np.stack([features(folder, r["src"]) for r in keep])
        delayed = np.stack([features(folder, r["older"]) for r in keep])
        labels = np.array([[r["direction"], int(r["button"])] for r in keep])
        parts.append((now, delayed, labels))
    preprocess_s = time.perf_counter() - t
    train, valid, test = parts
    majority = np.array([Counter(values).most_common(1)[0][0] for values in train[2].T])
    result = dict(
        eligible=n,
        split=[len(x[2]) for x in parts],
        heads=["17 directions including idle", "any button"],
        replay_lag=quantiles([r["lag"] for r in eligible]),
        majority=score(test[2], np.tile(majority, (len(test[2]), 1))),
        preprocess_s=round(preprocess_s, 3),
    )
    for augmented in (False, True):
        x = np.vstack(train[:2]) if augmented else train[0]
        y = np.tile(train[2], (2, 1)) if augmented else train[2]
        targets = np.column_stack([np.eye(17)[y[:, 0]], np.eye(2)[y[:, 1]]]).astype("float32")
        mu = x.mean(axis=0)
        std = np.maximum(x.std(axis=0), 0.03)

        def design(a):
            return np.column_stack([(a - mu) / std, np.ones(len(a), dtype="float32")])

        design_matrix = design(x)
        best = None

        def predict(a, w):
            pred = design(a) @ w
            return np.column_stack([pred[:, :17].argmax(axis=1), pred[:, 17:].argmax(axis=1)])

        for penalty in (10, 100, 1000, 10000):
            weights = np.linalg.solve(
                design_matrix.T @ design_matrix
                + penalty * np.eye(design_matrix.shape[1], dtype="float32"),
                design_matrix.T @ targets,
            )
            valid_correct = sum(score(valid[2], predict(z, weights))["joint"] for z in valid[:2])
            if best is None or valid_correct > best[0]:
                best = (valid_correct, penalty, weights)
        correct, penalty, weights = best
        result["lag_augmented" if augmented else "clean_only"] = dict(
            penalty=penalty,
            valid_joint=correct,
            parameters=int(weights.size),
            clean=score(test[2], predict(test[0], weights)),
            delayed=score(test[2], predict(test[1], weights)),
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    runs = {d: list(parse(args.root / d)) for d in DIRS}
    all_rows = sum(runs.values(), [])
    result = dict(
        sources={d: len(r) for d, r in runs.items()},
        seconds_p50_p95=timing(all_rows),
        distillation=experiment(args.root / "tune51", runs["tune51"]),
    )
    result["max_rss_mib"] = round(
        resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        / (2**20 if sys.platform == "darwin" else 1024),
        1,
    )
    print(json.dumps(result, indent=2))
