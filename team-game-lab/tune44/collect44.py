import mlx.core as mx
from run44 import D
import visual43 as V
import cv2
import json
from pathlib import Path
from florr_actor import draw_cursor
import numpy as np
from collections import Counter
import hashlib


def sources():
    for name in (
        "batch2",
        "batch4",
        "challenge",
        "orbitwide",
        "postwide",
        "studio4",
        "harbor4",
    ):
        root = D.parent / "link32" / name
        count = Counter()
        for row in map(json.loads, open(root / "scores.jsonl")):
            valid = (
                row.get("hit")
                and row["sent"]
                and row["after"]["status"] == "success"
                and row["after"]["method"] == "click"
                and int(row["after"]["score"]) - int(row["before"]["score"]) == 1
            )
            neg = row.get("negative") and not row["sent"]
            if not (valid or neg):
                continue
            g = row["game"]
            key = (g, bool(neg))
            if count[key] >= (12 if neg else 42):
                continue
            count[key] += 1
            origin = [row["x"], row["y"]]
            path = root / (row["key"] + ".png")
            if not path.exists():
                continue
            xy = [row["cmd"][k] for k in ("dx", "dy")] if valid else [0, 0]
            yield path, origin, [name, row["goal"], xy, valid, g]
        print(name, count, flush=True)
    for name in ["f1", "f3"]:
        r = json.loads((D / name / "events.jsonl").read_text())
        yield (
            D / name / "0.png",
            r["point"],
            ["online", r["goal"], [r["cmd"][k] for k in ("dx", "dy")], True, name],
        )
    base = Path.home() / ".dsh/team-game/training/mc-20261226-160342"
    for f in sorted(
        set(r["frame"] for r in map(json.loads, open(base / "steps.jsonl")))
    ):
        yield Path(f), None, ["archive", "", [0, 0], False, "view"]


def extract():
    cache = D / "extra"
    cache.mkdir(exist_ok=True)
    v = V.Vision()
    seen = set()
    for i, (path, origin, info) in enumerate(sources()):
        key = hashlib.sha256(path.read_bytes()).hexdigest()
        if key in seen:
            continue
        seen.add(key)
        file = cache / (key + ".npz")
        if file.exists():
            continue
        if i % 20 == 0:
            V.guard()
        im = cv2.imread(str(path))
        marked = im.copy()
        draw_cursor(marked, origin or [im.shape[1] // 2, im.shape[0] // 2])
        f = v.features(im, marked)
        np.savez(file, off=f[0], conf=f[1], z=f[2], meta=json.dumps(info))
    print("unique", len(seen), "peak", mx.get_peak_memory() / 2**30)


if __name__ == "__main__":
    extract()
