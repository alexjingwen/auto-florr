from contextfit50 import examples
from learn50 import read, X, T, Matcher, logistic, save, np
from context50 import context, neighbors
from vision49 import regions, describe


def report(scores, queries, xy, truth, stats):
    stats["frames"] += 1
    for j, n in enumerate(queries):
        i = scores[:, j].argmax()
        found = scores[i, j] > 0
        if n not in truth:
            stats["absent"] += 1
            stats["false_move"] += int(found)
        else:
            x, y, d = truth[n]
            stats["available"] += 1
            if not found:
                stats["miss"] += 1
            elif np.max(abs(xy[i] - [x, y])) < d:
                stats["correct"] += 1
            else:
                stats["wrong"] += 1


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
    models = {w: Matcher(X / f"support-{w}.npz") for w in (1, 3)}
    full = sorted(set(models[1].labels))
    ids = [full.index(n) for n in queries]
    base = np.load(X / "context-10.npy")
    for stage, im, lab in examples():
        boxes = regions(im)
        xy, rgb, _ = describe(im, np.empty((0, 3), "f"), boxes=boxes)
        f = context(im, boxes)
        local = f @ base[:-1] + base[-1]
        z = neighbors(boxes, local)
        if stage == "fit":
            hit = np.zeros(len(xy), bool)
            for name, x, y, d in lab:
                hit |= np.max(abs(xy - [x, y]), axis=1) < d
            tr.append((z, hit))
        else:
            dev.append(
                (
                    stage,
                    xy,
                    {n: (x, y, d) for n, x, y, d in lab},
                    z,
                    {w: m.predict(rgb, full) for w, m in models.items()},
                )
            )
    x, y = map(np.concatenate, zip(*tr))
    table = []
    for ratio in [0, 1, 3, 10, 30]:
        coef = logistic(x, y, ratio) if ratio else None
        if ratio:
            np.save(X / f"neighbor-{ratio}.npy", coef)
        for w in models:
            for tag in sorted(set(row[0] for row in dev)):
                for subset in ("shared", "expanded"):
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
                        scores = pred[w]
                        if ratio:
                            valid = feat @ coef[:-1] + coef[-1]
                            scores = np.where(valid[:, None] > 0, scores, -1e6)
                        if subset == "shared":
                            report(scores[:, ids], queries, xy, truth, stats)
                        else:
                            report(scores, full, xy, truth, stats)
                    table.append(
                        dict(weight=w, context=ratio, batch=tag, terms=subset, **stats)
                    )
    save(X / "neighbors.csv", table)


if __name__ == "__main__":
    main()
