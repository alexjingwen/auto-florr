"""Audit browser evidence and export a local, coordinate-free results table."""

import csv, hashlib, json, statistics
from pathlib import Path
from collections import Counter


def audit():
    digest = hashlib.sha256(Path("glyph24.safetensors").read_bytes()).hexdigest()
    seen = set()
    with Path("results.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        out = csv.writer(stream)
        out.writerow(
            [
                "分组",
                "场景",
                "样本编号",
                "目标",
                "应当操作",
                "实际操作",
                "手势",
                "结果",
                "推理毫秒",
                "模型置信度",
            ]
        )
        for tag, n in [
            ("train", 828),
            ("variety", 648),
            ("blind", 384),
            ("extended", 192),
        ]:
            if tag in ("blind", "extended"):
                assert digest in Path(tag + ".log").read_text()
            rows = list(map(json.loads, open(tag + "/scores.jsonl")))
            assert len(rows) == n and len({r["key"] for r in rows}) == n
            prev = {}
            scores = Counter()
            for r in rows:
                game, seed, i = r["key"].split("-")
                assert int(i) == r["i"] and game == r["game"]
                b, a = r["before"], r["after"]
                assert (
                    b["round"] == i == a["round"]
                    and b["goal"] == r["goal"] == a["goal"]
                )
                assert b["status"] == "ready" and int(b["score"]) == prev.get(
                    (game, seed), 0
                )
                hit = (
                    r["sent"]
                    and a["status"] == "success"
                    and int(a["score"]) == int(b["score"]) + 1
                )
                assert r["hit"] == hit and r["negative"] == (int(i) % 6 == 5)
                assert int(a["score"]) == int(b["score"]) + int(hit)
                if hit:
                    assert (
                        a["method"] == ("drag" if game == "dock" else "click")
                        and not r["negative"]
                    )
                prev[game, seed] = int(a["score"])
                h = hashlib.sha256(
                    (Path(tag) / (r["key"] + ".png")).read_bytes()
                ).digest()
                assert h not in seen
                seen.add(h)
                split = (
                    tag
                    if tag in ("blind", "extended")
                    else ("validation" if seed[:2] in ("35", "44") else "training")
                )
                if split == "training":
                    assert game != "echo"
                result = (
                    ("误操作" if r["sent"] else "正确停手")
                    if r["negative"]
                    else ("得分" if hit else "失败")
                )
                scores[split, result] += 1
                out.writerow(
                    [
                        split,
                        game,
                        r["key"],
                        r["goal"],
                        int(not r["negative"]),
                        int(r["sent"]),
                        a["method"],
                        result,
                        r["ms"],
                        r["cmd"].get("diagnostics", {}).get("probability", ""),
                    ]
                )
            print(tag, scores, "ms", statistics.median(r["ms"] for r in rows))
    print("unique", len(seen))


if __name__ == "__main__":
    audit()
