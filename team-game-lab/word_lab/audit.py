"""Recompute accuracy and event-level precision from saved browser receipts."""

import csv, hashlib, json, statistics, sys
from pathlib import Path
from collections import Counter


def read(tag):
    return [
        json.loads(l) for l in (Path(tag) / "scores.jsonl").read_text().splitlines()
    ]


def receipt(r):
    b, a = r["before"], r["after"]
    assert (
        b["round"] == a["round"] == str(r["i"]) and r["goal"] == b["goal"] == a["goal"]
    )
    assert b["status"] == "ready" and r["negative"] == (r["i"] % 6 == 5)
    hit = (
        r["sent"]
        and a["method"] == ("drag" if r["game"] == "dock" else "click")
        and a["status"] == "success"
    )
    assert hit == r["hit"] and int(a["score"]) - int(b["score"]) == int(hit)
    assert not (hit and r["negative"])
    return (
        "hit"
        if hit
        else "wrong"
        if r["sent"]
        else "reject"
        if r["negative"]
        else "miss"
    )


def audit(tags):
    sessions = {}
    with open("results.csv", "w", encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(
            [
                "批次",
                "场景",
                "回合",
                "词",
                "目标缺失",
                "已操作",
                "结果",
                "毫秒",
                "置信度",
            ]
        )
        for tag in tags:
            rows = read(tag)
            assert len({r["key"] for r in rows}) == len(rows)
            count = Counter()
            scores = Counter()
            last = {}
            for r in rows:
                if r["i"] and r["game"] in last:
                    assert last[r["game"]] == (r["x"], r["y"])
                cmd = r["cmd"]
                assert bool(cmd["act"]) == r["sent"]
                x, y = r["x"], r["y"]
                if r["sent"]:
                    a, b = cmd.get("drag") or (0, 0)
                    x += cmd["dx"] + a
                    y += cmd["dy"] + b
                last[r["game"]] = (x, y)
                res = receipt(r)
                game, seed, i = r["key"].split("-")
                assert int(i) == r["i"] and game == r["game"]
                assert int(r["before"]["score"]) == scores[game, seed]
                scores[game, seed] += int(r["hit"])
                info = r["cmd"].get("diagnostics", {})
                writer.writerow(
                    [
                        tag,
                        game,
                        r["key"],
                        r["goal"],
                        r["negative"],
                        r["sent"],
                        res,
                        r["ms"],
                        info.get("probability", ""),
                    ]
                )
                count[game, res] += 1
            rkey = [(r["key"], r["goal"], r["negative"], r["w"], r["h"]) for r in rows]
            sessions[tag] = rkey
            print(
                tag,
                len(rows),
                "ms",
                round(statistics.median(r["ms"] for r in rows), 2),
                "correct",
                sum(r["hit"] or (r["negative"] and not r["sent"]) for r in rows),
                "sent",
                sum(r["sent"] for r in rows),
                "hit",
                sum(r["hit"] for r in rows),
            )
            print(dict(count))
            print(
                "near",
                Counter(
                    (r["goal"], receipt(r))
                    for r in rows
                    if r["goal"] in ("确认", "确定")
                ),
            )
    for a, b in [("reference", "blind"), ("reference2", "transfer")]:
        if not {a, b} <= sessions.keys():
            continue
        assert sessions[a] == sessions[b]
        for before, after in zip(read(a), read(b)):
            if before["i"] == 0:
                assert (before["x"], before["y"]) == (after["x"], after["y"])
    if {"train", "more"} <= sessions.keys():
        seen = set()
        for tag, keys in sessions.items():
            if tag in ("reference", "reference2", "initial"):
                continue
            for key, *_ in keys:
                digest = hashlib.sha256(
                    (Path(tag) / (key + ".png")).read_bytes()
                ).digest()
                if digest in seen:
                    raise ValueError((tag, key))
                seen.add(digest)
        print("unique frame hashes excluding A/B repeats", len(seen))


if __name__ == "__main__":
    audit(sys.argv[1:])
