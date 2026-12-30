"""Train and ablate a source-region context head on real frames and augmented views."""

from learn50 import read, labels, X, T, Matcher, logistic, save, cv2, np
from context50 import context, rescore
from vision49 import regions, describe


def examples():
    rng = np.random.default_rng(5010)
    events = read(X / "events.jsonl")
    trials = [e for e in events if e["op"] in ("proposal", "equipped")]
    inventory = [
        (r["split"], r["path"], [q for q in r["labels"] if not q[0].startswith("主栏")])
        for r in read(T / "manifest.jsonl")
        if r["game"] == "inventory"
    ]
    paths = {
        str(r["path"]).split("/")[-1]: r["path"]
        for r in read(T / "manifest.jsonl")
        if r["game"] == "inventory"
    }
    for idx, e in enumerate(trials):
        p = X / "frames" / e["file"]
        if labels(p):
            inventory.append(("later_inventory" if idx else "fit", str(p), labels(p)))
    for stage, path, lab in inventory:
        im = cv2.imread(path)
        if stage == "fit":
            yield "fit", im, lab
            for _ in range(6):
                a = rng.uniform(0.65, 1)
                b, c = rng.uniform(0, 100), rng.uniform(0, 35)
                yield (
                    "fit",
                    cv2.warpAffine(
                        im,
                        np.float32([[a, 0, b], [0, a, c]]),
                        (im.shape[1], im.shape[0]),
                    ),
                    [(n, x * a + b, y * a + c, d * a) for n, x, y, d in lab],
                )
        else:
            yield "original" if stage == "test" else stage, im, lab
    for e in read(T / "stress/events.jsonl"):
        if e["pair"][0] == e["pair"][1]:
            continue
        a = e["scale"]
        b, c = e["offset"]
        yield (
            "scaled",
            cv2.imread(str(T / "stress" / f"{e['i']}.png")),
            [
                (n, x * a + b, y * a + c, d * a)
                for n, x, y, d in labels(paths[e["file"]])
            ],
        )
    for i, e in enumerate([e for e in events if e["op"] == "battle"][:80]):
        if i % 4 in [0, 2]:
            yield (
                "field" if i % 4 == 0 else "fit",
                cv2.imread(str(X / "frames" / e["file"])),
                [],
            )
    for e in [e for e in events if e["op"] == "battle" and e["phase"] == "retry"][:20]:
        yield "unseen_field", cv2.imread(str(X / "frames" / e["file"])), []


def main():
    data = read(T / "manifest.jsonl")
    vocab = [
        {n for n, *_ in r["labels"] if not n.startswith("主栏")}
        for r in data
        if r["game"] == "inventory" and r["split"] == "fit"
    ]
    queries = sorted(set.union(*vocab) - set.intersection(*vocab))
    tr = []
    dev = []
    models = {w: Matcher(X / f"support-{w}.npz") for w in (0.25, 1, 3)}
    for stage, im, lab in examples():
        boxes = regions(im)
        xy, rgb, _ = describe(im, np.empty((0, 3), "f"), boxes=boxes)
        f = context(im, boxes)
        if stage == "fit":
            hit = np.zeros(len(xy), bool)
            for name, x, y, d in lab:
                hit |= np.max(abs(xy - [x, y]), axis=1) < d
            tr.append((f, hit))
        else:
            dev.append(
                (
                    stage,
                    xy,
                    {n: (x, y, d) for n, x, y, d in lab},
                    f,
                    {w: m.predict(rgb, queries) for w, m in models.items()},
                )
            )
    x, y = map(np.concatenate, zip(*tr))
    print(len(tr), len(y), sum(y), flush=True)
    table = []
    for ratio in [1, 3, 10]:
        coef = logistic(x, y, ratio)
        np.save(X / f"context-{ratio}.npy", coef)
        for w in models:
            for tag in sorted(set(row[0] for row in dev)):
                stats = dict(
                    frames=0,
                    available=0,
                    correct=0,
                    miss=0,
                    wrong=0,
                    absent=0,
                    false_move=0,
                )
                for stage, xy, truth, feat, pred in dev:
                    if stage != tag:
                        continue
                    stats["frames"] += 1
                    scores = rescore(pred[w], feat, coef)
                    for j, n in enumerate(queries):
                        i = scores[:, j].argmax()
                        found = scores[i, j] > 0
                        if n not in truth:
                            stats["absent"] += 1
                            stats["false_move"] += int(found)
                        else:
                            x0, y0, d = truth[n]
                            stats["available"] += 1
                            if not found:
                                stats["miss"] += 1
                            elif np.max(abs(xy[i] - [x0, y0])) < d:
                                stats["correct"] += 1
                            else:
                                stats["wrong"] += 1
                table.append(dict(weight=w, context=ratio, batch=tag, **stats))
    save(X / "context.csv", table)


if __name__ == "__main__":
    main()
