from pathlib import Path
import cv2
import numpy as np
import os
from match50 import features, Matcher
from vision49 import describe
from records49 import read, T, growth
from score49 import save

X = Path(os.environ["X"])


def feat(im):
    x, r, _ = describe(im, np.empty((0, 3), "f"))
    return x, r


def labels(p):
    return [
        (growth.label(c), x + w / 2, y + h / 2, min(w, h) / 2)
        for c in growth.read(p).get("bagCards", [])
        for x, y, w, h in [c["box"]]
    ]


def make():
    data = read(T / "manifest.jsonl")
    train = []
    dev = []
    for i, r in enumerate(data):
        if r["game"] != "inventory":
            continue
        if r["split"] == "fit":
            for j in range(11):
                with np.load(T / "tiles" / f"{i}-{j}.npz") as a:
                    for n, t in zip(a["names"], a["ids"]):
                        if not n.startswith("主栏"):
                            train.append((n, a["rgb"][t], str(i), j))
        else:
            lab = [q for q in r["labels"] if not q[0].startswith("主栏")]
            dev.append(("original", lab, *feat(cv2.imread(r["path"]))))
    old = {n for n, _, _, _ in train}
    for r in read(T / "stress/events.jsonl"):
        if r["pair"][0] == r["pair"][1]:
            continue
        path = next(p["path"] for p in data if Path(p["path"]).name == r["file"])
        a = r["scale"]
        b, c = r["offset"]
        lab = [(n, x * a + b, y * a + c, d * a) for n, x, y, d in labels(path)]
        dev.append(
            ("scaled", lab, *feat(cv2.imread(str(T / "stress" / f"{r['i']}.png"))))
        )
    # An actual pre-hover observation. Treat this frame as training data only.
    entry = next(r for r in read(X / "events.jsonl") if r["op"] == "proposal")
    p = X / "frames" / entry["file"]
    im = cv2.imread(str(p))
    lab = labels(p)
    rng = np.random.default_rng(501)
    for j in range(11):
        a, b, c = (
            (1.0, 0.0, 0.0)
            if j == 0
            else (rng.uniform(0.68, 1.0), rng.uniform(0, 120), rng.uniform(0, 33))
        )
        f = cv2.warpAffine(
            im, np.float32([[a, 0, b], [0, a, c]]), (im.shape[1], im.shape[0])
        )
        xy, rgb = feat(f)
        for n, x, y, d in lab:
            dist = np.linalg.norm(xy - [x * a + b, y * a + c], axis=1)
            if dist.min() < a * d:
                train.append((n, rgb[dist.argmin()], "live", j))
        if not j:
            dev.append(("feedback", lab, xy, rgb))
    import florr_status

    disconnected = []
    for p in sorted((X / "frames").glob("*.png"), key=lambda a: a.stat().st_mtime)[:35]:
        if p.stem == "lobbycheck":
            continue
        state = florr_status.classify(str(p))
        if state in ["lost", "unknown"]:
            xy, rgb = feat(cv2.imread(str(p)))
            disconnected.append((state, xy, rgb))
    return train, dev, old, disconnected


def logistic(x, y, weight):
    mean = x.mean(0)
    std = x.std(0) + 1e-6
    z = np.column_stack(((x - mean) / std, np.ones(len(x))))
    b = np.zeros(z.shape[1])
    w = np.where(y, weight, 1.0)
    for j in range(30):
        p = 1 / (1 + np.exp(-np.clip(z @ b, -35, 35)))
        g = z.T @ (w * (p - y)) + b
        h = z.T @ ((w * p * (1 - p))[:, None] * z) + np.eye(z.shape[1])
        b -= np.linalg.solve(h, g)
    return np.r_[b[:-1] / std, b[-1] - mean @ (b[:-1] / std)]


def main():
    train, dev, old, other = make()
    names = np.array([v[0] for v in train])
    rgb = np.stack([v[1] for v in train])
    refs = np.array([i for i, (n, r, g, j) in enumerate(train) if j == 0])
    x = features(rgb, rgb[refs])
    y = names[:, None] == names[refs][None]
    mask = np.array([j > 0 for n, r, g, j in train])
    positives = x[y & mask[:, None]]
    negatives = x[~y]
    external = np.concatenate(
        [features(a, rgb[refs]).reshape(-1, x.shape[-1]) for _, _, a in other[::2]]
    )
    print(
        "examples",
        len(train),
        len(refs),
        len(old),
        len(set(names)),
        len(positives),
        len(negatives),
        len(external),
        len(other),
        flush=True,
    )
    # Mine close mismatched appearances only from training frames.
    rng = np.random.default_rng(507)

    def hard(a):
        return np.vstack(
            [
                a[np.argsort(a[:, 2])[: len(positives) * 2]],
                a[rng.integers(len(a), size=len(positives))],
            ]
        )

    neg = np.concatenate([hard(negatives), hard(external)])
    f = np.vstack([positives, neg])
    target = np.arange(len(f)) < len(positives)
    reports = []
    queries = sorted(old)
    for weight in [0.05, 0.25, 1, 3, 8]:
        coef = logistic(f, target, weight)
        file = X / f"support-{weight}.npz"
        np.savez(file, coef=coef, rgb=rgb[refs], labels=names[refs])
        m = Matcher(file)
        for batch in ["original", "scaled", "feedback", "transition"]:
            sums = dict(available=0, correct=0, miss=0, wrong=0, absent=0, false_move=0)
            cases = [(t, l, p, c) for t, l, p, c in dev if t == batch]
            if batch == "transition":
                cases = [(q, [], p, c) for q, p, c in other[1::2]]
            for _, label, xy, r in cases:
                scores = m.predict(r, queries)
                truth = {n: (x, y, d) for n, x, y, d in label}
                for j, n in enumerate(queries):
                    selected = scores[:, j].argmax()
                    found = scores[selected, j] > 0
                    if n not in truth:
                        sums["absent"] += 1
                        sums["false_move"] += int(found)
                    else:
                        x, y, d = truth[n]
                        sums["available"] += 1
                        if not found:
                            sums["miss"] += 1
                        elif np.max(abs(xy[selected] - [x, y])) < d:
                            sums["correct"] += 1
                        else:
                            sums["wrong"] += 1
            reports.append(dict(weight=weight, batch=batch, **sums))
    save(X / "support.csv", reports)


if __name__ == "__main__":
    main()
