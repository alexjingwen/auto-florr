"""Audit only. No imports by the AutoPlay worker or training code."""

from dataset46 import cache, records, T
from plan46 import valid
from run44 import model, parse_action, is_idle
from learn44 import Candidate, gesture
from final44 import features_at
from index46 import save, lines
from collections import Counter, defaultdict
import os, json


def directions():
    # Offline labels, including misses. Exclude ambiguous bare left/right mouse terms.
    policy = Candidate(model(), os.environ["CANDIDATES"].split(","))
    results = defaultdict(Counter)
    for r in records("run2"):
        p = r["goal"]
        if r["game"] not in ["runner", "lights"] or not valid(p):
            continue
        options = [
            key
            for d, key in zip("上下左右", ["Up", "Down", "Left", "Right"])
            if f"方向键{d}" in p or f"按向{d}键" in p or f"Arrow{key}" in p
        ]
        if len(options) != 1:
            continue
        feat = features_at(cache(r))
        for name, pred in policy.decode(*feat, p).items():
            a = parse_action(pred)
            x = results[name]
            x["total"] += 1
            x["exact"] += int(
                a["keys_33ms"] == gesture(options[0]) and not any(a["mouse"].values())
            )
            x["idle"] += int(is_idle(a))
            if name == "replay44-anchor-16":
                x["mismatch"] += int(a != r["action"])
    print(dict(results))
    save(
        "directions",
        [
            dict(model=name, total=x["total"], exact=x["exact"], idle=x["idle"])
            for name, x in results.items()
        ],
    )


def pairs(names):
    data = []
    totals = defaultdict(Counter)
    for name in names:
        events = lines(T / name / "events.jsonl")
        steps = iter(
            zip(
                lines(T / name / "inputs.jsonl"),
                lines(T / name / "trace.jsonl"),
                strict=True,
            )
        )
        group = defaultdict(Counter)
        with (T / name / "receipts.jsonl").open("w") as f:
            for e in events:
                tag = e["model"]
                c = group[tag, e["game"]]
                if e["wait"]:
                    result = (
                        e["result"]
                        if e["result"] in ("wait", "misfire")
                        else "invalid_wait"
                    )
                elif "score" in e["steps"]:
                    result = "score"
                elif set(e["steps"]) == {"idle"}:
                    result = "empty"
                else:
                    result = "invalid" if "invalid" in e["steps"] else "other"
                c[result] += 1
                for j, status in enumerate(e["steps"]):
                    a, t = next(steps)
                    assert a["i"] == e["i"] == t["i"]
                    path = T / name / f"{a['n']}.png"
                    assert path.is_file()
                    print(
                        json.dumps(
                            dict(
                                scene=e["i"],
                                game=e["game"],
                                wait=e["wait"],
                                seed=a["seed"],
                                frame=path.name,
                                start=a["start"],
                                model=tag,
                                prompt=t["prompt"],
                                action=a["actions"][tag],
                                result=status,
                                step=j,
                                final=e["after"] if j == len(e["steps"]) - 1 else None,
                            ),
                            ensure_ascii=False,
                        ),
                        file=f,
                    )
            assert next(steps, None) is None
        for (tag, g), c in group.items():
            assert sum(c.values()) == 6
            totals[tag].update(c)
            data.append(
                dict(
                    batch=name,
                    model=tag,
                    game=g,
                    **{
                        k: c[k]
                        for k in (
                            "score",
                            "empty",
                            "other",
                            "invalid",
                            "wait",
                            "misfire",
                            "invalid_wait",
                        )
                    },
                )
            )
    save("browser", data)
    print(dict(totals))


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1:
        pairs(sys.argv[1:])
    else:
        directions()
