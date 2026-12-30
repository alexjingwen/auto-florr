"""Region retrieval with a learned rejection logit. No layout or game constants."""

import numpy as np


def vector(rgb):
    # Use local contrast and appearance. De-emphasize the outer border of a proposal.
    data = rgb[:, 3:-3, 3:-3].astype(np.float32) / 255
    gray = data.mean(-1)
    z = gray - gray.mean((1, 2), keepdims=True)
    z /= np.sqrt((z * z).mean((1, 2), keepdims=True) + 0.003)
    return data, z


def features(rgb, ref):
    a, z = vector(rgb)
    b, q = vector(ref)

    def sq(x, y):
        x = x.reshape(len(x), -1)
        y = y.reshape(len(y), -1)
        return np.maximum(
            0,
            (x * x).mean(1)[:, None] + (y * y).mean(1)[None] - 2 * x @ y.T / x.shape[1],
        )

    def pool(x):
        return x.reshape(len(x), 6, 3, 6, 3, -1).mean((2, 4))

    return np.stack(
        [
            sq(a.mean((1, 2)), b.mean((1, 2))),
            sq(a, b),
            sq(pool(a), pool(b)),
            sq(pool(z), pool(q)),
            sq(z, q),
            sq(z[:, 3:-3, 3:-3], q[:, 3:-3, 3:-3]),
        ],
        -1,
    )


class Matcher:
    def __init__(self, path):
        with np.load(path) as a:
            self.samples = a["rgb"]
            self.labels = a["labels"]
            self.coef = a["coef"]

    def predict(self, rgb, names):
        f = features(rgb, self.samples)
        logits = f @ self.coef[:-1] + self.coef[-1]
        scores = np.column_stack([logits[:, self.labels == n].max(1) for n in names])
        return np.where(scores >= logits.max(1, keepdims=True) - 1e-6, scores, -1e6)

    def locate(self, xyz, rgb, name):
        if name not in self.labels:
            return None
        values = self.predict(rgb, [name])[:, 0]
        j = values.argmax()
        return xyz[j].tolist() if values[j] > 0 else None
