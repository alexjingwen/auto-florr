"""只在冻结权重并实测之后运行，按整帧和候选像素复核留出页。"""

from collections import Counter
import hashlib
import sys
import cv2
import numpy as np
from env30 import guard, here
from fit import prepare, sources, family, fingerprint
from audit import load, verify
from word_actor import proposals


def inspect(tags, wide=False):
    guard(True)
    train, (_, valid) = prepare(4, render=True)
    pixels = {fingerprint(tile) for tile in np.asarray(train[0])}
    shapes = {family(tile) for tile in np.asarray(train[0])}
    if shapes.intersection(map(family, valid)):
        raise ValueError("validation glyphs leaked")
    previous = {row[-1] for flag in (True, False) for row in sources(flag, 4)}
    for tag in tags:
        rows = load(tag)
        count = Counter()
        for i, (r, receipt) in enumerate(zip(rows, verify(rows))):
            if i % 64 == 0:
                guard()
            buf = (here / tag / (r["key"] + ".png")).read_bytes()
            if hashlib.sha256(buf).hexdigest() in previous:
                raise ValueError("frame reused")
            img = cv2.imdecode(np.frombuffer(buf, np.uint8), 1)
            candidates = [t for t, _ in proposals(img, whole=True, wide=wide)]
            identical = sum(fingerprint(t) in pixels for t in candidates)
            similar = sum(family(t) in shapes for t in candidates)
            count.update(
                frames=1,
                candidates=len(candidates),
                identical=identical,
                similar=similar,
            )
            if not similar:
                count["novel_frames"] += 1
                count["novel_correct"] += int(receipt in ("hit", "reject"))
        print(tag, dict(count))


if __name__ == "__main__":
    inspect([tag for tag in sys.argv[1:] if tag != "--wide"], wide="--wide" in sys.argv)
