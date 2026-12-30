"""Experimental variable-length word head. Learn complete gestures and abstention from game receipts."""

from pathlib import Path
import numpy as np, os, json, subprocess, cv2, unicodedata
import mlx.core as mx, mlx.nn as nn
from mlx.optimizers import AdamW
from learn44 import V, gesture
from run44 import D

T = Path(os.environ["T"])
vocab = json.loads((D / "extended.json").read_text())


def norm(word):
    return "".join(
        x for x in unicodedata.normalize("NFKC", word.lower()) if x.isalnum()
    )


def pair(p, word):
    q = norm(p)
    w = norm(word["text"])
    return [*V.similar(q, [w])[0], float(w in q), word["score"], 0.0]


def features(p, words):
    return np.array([[0, 0, 0, 0, 1]] + [pair(p, w) for w in words], dtype="f")


class Head(nn.Module):
    def __init__(self):
        super().__init__()
        self.proj = nn.Linear(5, 32)
        self.out = nn.Linear(32, len(vocab))

    def __call__(self, x):
        return self.out(nn.gelu(self.proj(x)))


def data(name):
    for r in map(json.loads, (T / (name + ".jsonl")).read_text().splitlines()):
        word = r["goal"].split("「")[1].split("」")[0]
        keys = gesture() if r["wait"] else r["cmd"]["keys"]
        pos = 0
        if not r["wait"]:
            hit = [i for i, w in enumerate(r["words"]) if norm(word) == norm(w["text"])]
            if len(hit) != 1:
                yield None, r
                continue
            pos = hit[0] + 1
        yield (
            (
                features(r["goal"], r["words"]),
                pos * len(vocab) + vocab.index(json.dumps(keys)),
            ),
            r,
        )


def train():
    mx.random.seed(479)
    head = Head()
    opt = AdamW(0.019)
    samples = [
        a for name in ["regular", "short"] for a, r in data(name) if a is not None
    ]
    n = max(len(x) for x, y in samples)
    x = mx.array(np.stack([np.pad(x, ((0, n - len(x)), (0, 0))) for x, y in samples]))
    labels = mx.array([y for x, y in samples])

    def loss(m):
        return nn.losses.cross_entropy(
            m(x).reshape(len(x), -1), labels, reduction="mean"
        )

    update = nn.value_and_grad(head, loss)
    for i in range(120):
        v, g = update(head)
        opt.update(head, g)
        mx.eval(head.parameters(), v, opt.state)
    head.save_weights(str(T / "read47.safetensors"))
    print("fit", len(samples), v.item())
    for name in ("regular", "short", "confirm"):
        pairs = list(data(name))
        print(
            name,
            sum(
                a is not None and mx.argmax(head(mx.array(a[0]))).item() == a[1]
                for a, r in pairs
            ),
            len(pairs),
        )


def predict(file, pt, p):
    words = json.loads(subprocess.check_output([T / "text47", file], text=True))
    head = Head()
    head.load_weights(str(T / "read47.safetensors"))
    head.eval()
    idx = mx.argmax(head(mx.array(features(p, words)))).item()
    j, k = divmod(idx, len(vocab))
    im = cv2.imread(str(file))
    if j:
        box = words[j - 1]["box"]
        delta = (
            np.rint(np.mean(np.reshape(box, (2, 2)), axis=0) * im.shape[1::-1] - pt)
            .astype(int)
            .tolist()
        )
    else:
        delta = [0, 0]
    return dict(
        thought="",
        mouse=dict(dx=delta[0], dy=delta[1], wheel=0),
        keys_33ms=json.loads(vocab[k]),
    )


if __name__ == "__main__":
    train()
