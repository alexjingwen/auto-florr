"""Use the on/off vocabulary and real post-training observations, one per local event."""

from learn50 import read, feat, labels, cv2, save, X, T, Matcher, np, make


def rows():
    tr, dev, old, other = make()
    data = read(T / "manifest.jsonl")
    vocab = [
        {n for n, *_ in r["labels"] if not n.startswith("主栏")}
        for r in data
        if r["game"] == "inventory" and r["split"] == "fit"
    ]
    queries = sorted(set.union(*vocab) - set.intersection(*vocab))
    cases = [(t, l, p, c) for t, l, p, c in dev if t in ["original", "scaled"]]
    events = read(X / "events.jsonl")
    evals = [e for e in events if e["op"] in ["proposal", "equipped"]][1:]
    for e in evals:
        path = X / "frames" / e["file"]
        if not path.exists():
            continue
        lab = labels(path)
        if lab:
            cases.append(("later_inventory", lab, *feat(cv2.imread(str(path)))))
    for e in [e for e in events if e["op"] == "battle"][:80:4]:
        path = X / "frames" / e["file"]
        if path.exists():
            cases.append(("field", [], *feat(cv2.imread(str(path)))))
    for weight in [0.05, 0.25, 1, 3, 8]:
        m = Matcher(X / f"support-{weight}.npz")
        for batch in sorted(set(t for t, *_ in cases)):
            sums = dict(
                frames=0,
                available=0,
                correct=0,
                miss=0,
                wrong=0,
                absent=0,
                false_move=0,
            )
            for tag, label, xy, r in cases:
                if tag != batch:
                    continue
                sums["frames"] += 1
                scores = m.predict(r, queries)
                truth = {n: (x, y, d) for n, x, y, d in label}
                for j, n in enumerate(queries):
                    i = scores[:, j].argmax()
                    found = scores[i, j] > 0
                    if n not in truth:
                        sums["absent"] += 1
                        sums["false_move"] += int(found)
                    else:
                        x, y, d = truth[n]
                        sums["available"] += 1
                        if not found:
                            sums["miss"] += 1
                        elif np.max(abs(xy[i] - [x, y])) < d:
                            sums["correct"] += 1
                        else:
                            sums["wrong"] += 1
            yield dict(weight=weight, batch=batch, **sums)


if __name__ == "__main__":
    save(X / "comparable.csv", list(rows()))
