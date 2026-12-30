from run44 import model, draw_cursor
from precision44 import Precision
from live47 import T, check
import numpy as np, sys, json, cv2


def rows(name):
    return list(map(json.loads, (T / name / "events.jsonl").read_text().splitlines()))


def capture(names):
    v = Precision(model())
    for name in names:
        for r in rows(name):
            f = T / name / (str(r["i"]) + ".npz")
            if f.exists():
                continue
            check()
            im = cv2.imread(str(f.with_suffix(".png")))
            marked = im.copy()
            draw_cursor(marked, [im.shape[1] // 2, im.shape[0] // 2])
            o, c, z = v.features(im, marked)
            np.savez(f, off=o, conf=c, z=z)
        print(name, len(rows(name)))


if __name__ == "__main__":
    capture(sys.argv[1:])
