from learn44 import Candidate
import visual43 as V
import mlx.core as mx
import numpy as np
from run44 import model
from collections import Counter
from policy38_live import isolate
from localize41 import patch, load, SIDE


class Precision:
    def __init__(self, m):
        self.v = m.vision
        self.cursor = V.B.Cursor()
        self.cursor.load_weights(str(V.HOME / "tune41/cursor36.safetensors"))
        self.cursor.eval()
        self.refiner = load(V.HOME / "tune41/local.safetensors")

    def corrected(self, im, marked, f):
        off, conf, z = f
        point = np.array(V.B.locate(self.v.c, marked)[:2])
        clean = isolate(im, marked)
        if clean is None:
            raise ValueError("inconsistent overlay")
        cursor = np.array(V.B.locate(self.cursor, clean)[:2])
        points = off[1:] + point
        patches = np.stack([patch(im, x, y) for x, y in points])
        delta = np.asarray(self.refiner(mx.array(patches))) * SIDE
        result = off.copy()
        result[1:] = np.rint(points + delta - cursor).astype(int)
        return result, conf, z

    def features(self, im, marked):
        return self.corrected(im, marked, self.v.features(im, marked))


if __name__ == "__main__":
    from offline44 import histories

    m = model()
    other = Candidate(m, ["balance44-22"])
    m.vision = Precision(m)
    print(Counter((g, y) for g, t, y in histories(m, other) if t != "transfer43"))
