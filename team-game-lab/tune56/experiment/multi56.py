import os, sys, time, json, random
from pathlib import Path
import numpy as np
from records56 import store
from policy56 import Decision, load, tokens
from compact_act_server import resource_issue


def all_paths(d):
    paths = {}

    def walk(node, p, steps):
        if None in node:
            paths[node[None]] = steps
            return
        if len(node) == 1:
            i = next(iter(node))
            walk(node[i], p + (i,), steps)
            return
        from policy56 import hidden, distribution

        if p not in d.cache:
            h = hidden(d.prompt + p)
            ids = np.asarray(sorted(node), np.int32)
            d.cache[p] = (h, ids, distribution(d.base, h, ids, d.model, d.temp))
        for j, i in enumerate(d.cache[p][1]):
            walk(node[i], p + (int(i),), steps + [(p, j)])

    walk(d.menu, (), [])
    return paths


def main():
    rows = json.loads((Path(os.environ["W"]) / "balanced.json").read_text())
    random.Random(56).shuffle(rows)
    base, _ = load(".", None)
    for i, r in enumerate(rows):
        path = Path("aux") / (r["id"] + ".npz")
        if path.exists():
            continue
        while resource_issue():
            time.sleep(10)
        rng = np.random.default_rng(411 + i)
        idx = rng.permutation(len(r["choices"]))
        labels = [r["choices"][j] for j in idx]
        gr = np.asarray(r["grades"])[idx]
        assert len(set(labels)) == len(labels)
        d = Decision(r["game"], r["state"], labels, base, temp=2.1)
        paths = all_paths(d)
        draws = [d.draw(rng) for _ in range(16)]
        grades = dict(zip(labels, gr.tolist()))
        rewards = [
            float(np.dot(grades[s], [1, -1.5, -0.4, -0.2, -0.8])) for s, _ in draws
        ]
        store(
            path,
            d,
            draws,
            rewards,
            r["game"],
            r["split"],
            dict(
                grades=grades,
                paths={
                    s: {str(list(d.cache).index(p)): j for p, j in steps}
                    for s, steps in paths.items()
                },
                source=r["source"],
                group=r["group"],
            ),
        )
        if i % 10 == 0:
            print(i, r["game"], time.strftime("%T"), flush=True)


if __name__ == "__main__":
    main()
