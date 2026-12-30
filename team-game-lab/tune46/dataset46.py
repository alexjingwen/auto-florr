import os, json, hashlib
from pathlib import Path
import numpy as np

T = Path(os.environ["T"])


def records(run):
    for r in map(json.loads, (T / run / "events.jsonl").read_text().splitlines()):
        yield dict(r, run=run, id=run + "/" + r["episode"] + "/" + str(r["step"]))


def key(r):
    return r["sha"] + "-" + "-".join(map(str, r["cursor"]))


def cache(r):
    return T / "cache" / (key(r) + ".npz")


def extract(runs):
    from run44 import model, draw_cursor, V
    from precision44 import Precision
    import cv2

    (T / "cache").mkdir(exist_ok=True, mode=0o700)
    actor = Precision(model())
    for name in runs:
        for i, r in enumerate(records(name)):
            if cache(r).exists():
                continue
            V.guard()
            path = T / name / "frames" / r["before"]
            assert hashlib.sha256(path.read_bytes()).hexdigest() == r["sha"]
            im = cv2.imread(str(path))
            marked = im.copy()
            draw_cursor(marked, r["cursor"])
            o, c, z = actor.features(im, marked)
            np.savez(cache(r), off=o, conf=c, z=z)
            if i % 20 == 0:
                print(name, i)


if __name__ == "__main__":
    import sys

    extract(sys.argv[1:])
