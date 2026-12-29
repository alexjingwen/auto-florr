"""Audit click and drag receipts without consulting page internals or reference boxes."""

import argparse, csv, hashlib, json, statistics
from collections import Counter
from pathlib import Path
from labels import absent, BUTTONS


def load(tag):
    return [
        json.loads(l) for l in (Path(tag) / "scores.jsonl").read_text().splitlines()
    ]


def verify(rows):
    seen = set()
    for r in rows:
        k = r["key"]
        game, seed, i = k.split("-")
        assert (
            game == r["game"] and seed.isdigit() and k not in seen and int(i) == r["i"]
        )
        seen.add(k)
        a, b = r["after"], r["before"]
        assert r["goal"] == b["goal"] == a["goal"] and r["goal"] in BUTTONS
        assert (
            r["negative"] == absent(game, int(i))
            and b["round"] == i == a["round"]
            and b["status"] == "ready"
        )
        hit = (
            r["sent"]
            and a["method"] == ("drag" if game == "dock" else "click")
            and a["status"] == "success"
        )
        assert r["hit"] == hit and int(a["score"]) - int(b["score"]) == int(hit)
        assert not (r["negative"] and hit)
        assert r["sent"] == bool(r["cmd"]["act"])
        yield (
            "hit"
            if hit
            else "wrong"
            if r["sent"]
            else "reject"
            if r["negative"]
            else "miss"
        )


def summarize(tags):
    sessions = {}
    checked = set()
    seen = set()
    with open("results.csv", "w", encoding="utf-8-sig", newline="") as out:
        w = csv.writer(out)
        w.writerow(
            [
                "批次",
                "回合",
                "界面",
                "词",
                "目标缺失",
                "已操作",
                "结果",
                "毫秒",
                "模型分数",
            ]
        )
        for tag in tags:
            rows = load(tag)
            scores = list(verify(rows))
            sessions[tag] = [(r["key"], r["goal"], r["negative"]) for r in rows]
            print(
                tag,
                len(rows),
                dict(Counter(scores)),
                "median_ms",
                round(statistics.median(r["ms"] for r in rows), 2),
            )
            by_word = Counter()
            for r, res in zip(rows, scores):
                # Compare one copy of each unique task across all collected runs.
                # A/B repeats share the task key and may show different running scores.
                if r["key"] not in checked:
                    checked.add(r["key"])
                    digest = hashlib.sha256(
                        (Path(tag) / (r["key"] + ".png")).read_bytes()
                    ).digest()
                    assert digest not in seen, r["key"]
                    seen.add(digest)
                by_word[r["goal"], res] += 1
                w.writerow(
                    [
                        tag,
                        r["key"],
                        r["game"],
                        r["goal"],
                        r["negative"],
                        r["sent"],
                        res,
                        r["ms"],
                        r["cmd"].get("diagnostics", {}).get("probability", ""),
                    ]
                )
            print(dict(by_word))
    for before, after in [
        ("aligned", "blind"),
        ("reference", "blind"),
        ("previous", "regression"),
        ("earlier", "unseen"),
        ("control", "oldfinal"),
        ("blind", "repeat"),
        ("orbitbase", "orbittest"),
        ("unseen", "studio4"),
        ("repeat", "harbor4"),
        ("control", "legacy4"),
        ("fresh", "fresh4"),
        ("fresh4", "freshwide"),
        ("orbittest", "orbitwide"),
        ("legacy4", "legacywide"),
        ("postbase", "postwide"),
        ("transfer4", "transferwide"),
    ]:
        if before in sessions and after in sessions:
            assert sessions[before] == sessions[after]
            diffs = sum(
                (a["w"], a["h"]) != (b["w"], b["h"])
                for a, b in zip(load(before), load(after))
            )
            print("size_differences", before, after, diffs)
            ok = lambda score: score in ("hit", "reject")
            pairs = Counter(
                (ok(a), ok(b))
                for a, b in zip(verify(load(before)), verify(load(after)))
            )
            print(
                "paired",
                before,
                after,
                "gained",
                pairs[False, True],
                "lost",
                pairs[True, False],
            )
    print("unique", len(seen))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("tags", nargs="+")
    summarize(parser.parse_args().tags)
