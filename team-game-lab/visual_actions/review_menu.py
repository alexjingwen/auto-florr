"""Offline diagnostic on distinct review frames. Neither clicks nor submits images."""

import hashlib
import json
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

from link_model import (
    Actor,
    decode,
    encode,
    florr_actor,
    guard,
    mx,
    pixels,
    roles,
    root,
)
from menu_gate import menu


def review():
    a = Actor("link.safetensors", "menu.safetensors")
    checks = [("enter", "lobby"), ("recover", "unknown"), ("ack", "offline")]

    def digest(im):
        return hashlib.sha256(im.tobytes()).digest()

    excluded = {
        digest(cv2.imread(r["file"]))
        for r in json.loads(Path("florr.json").read_text())
    }
    counts = Counter()
    for path in sorted((root / "training/actor-review").glob("*/sample.json")):
        meta = json.loads(path.read_text())
        if meta.get("game") != "florr" or not path.with_name("actor.png").exists():
            continue
        im = cv2.imread(str(path.with_name("actor.png")))
        key = digest(im)
        if key in excluded:
            continue
        excluded.add(key)
        controls = [
            florr_actor.named_control(im, t, state, label)
            for (t, state), label in zip(checks, menu)
        ]
        known = [name for name, ctrl in zip(menu, controls) if ctrl]
        if len(known) == 1:
            truth = known[0]
            counts["confirmed"] += 1
        elif not known and meta["objective"]["task"] == "play":
            truth = None
            counts["play_unconfirmed"] += 1
        else:
            counts["skipped"] += 1
            continue
        guard()
        rgb = pixels(im)
        z = encode(a.v, rgb)
        logits, delta = a.m(mx.array(rgb)[None], z[None])
        points = decode(
            np.asarray(logits[0]),
            np.asarray(delta[0]),
            [roles.index(label) for label in menu],
            im.shape[1],
            im.shape[0],
        )
        for label, (x, y, score), control in zip(menu, points, controls):
            what = (
                "other" if truth is None else "match" if label == truth else "mismatch"
            )
            counts[what + "_queries"] += 1
            for version, yes in [
                ("raw", score >= 7),
                ("gated", score >= 7 and a.menu.allows(z, label)),
            ]:
                if not yes:
                    continue
                counts[version + "_" + what] += 1
                if control:
                    _, left, top, w, h = control
                    counts[version + "_in_box"] += int(
                        left <= x < left + w and top <= y < top + h
                    )
    print(json.dumps(counts))


if __name__ == "__main__":
    review()
