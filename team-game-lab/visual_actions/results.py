"""Generate a local CSV and a self-contained, read-only viewer from actual runs."""

import base64
import csv
import hashlib
import json
import statistics
import subprocess
from collections import Counter
from pathlib import Path


def read(run):
    return [
        json.loads(x) for x in (Path(run) / "scores.jsonl").read_text().splitlines()
    ]


def b64(f):
    return "data:image/png;base64," + base64.b64encode(f.read_bytes()).decode()


def generate():
    data = []
    digest = hashlib.sha256(Path("link.safetensors").read_bytes()).hexdigest()
    with Path("chess_results.csv").open("w", encoding="utf-8-sig", newline="") as dst:
        out = csv.writer(dst)
        out.writerow(
            [
                "棋盘",
                "题库索引",
                "文字目标",
                "手势",
                "已执行",
                "成功",
                "状态",
                "推理毫秒",
                "单步毫秒",
            ]
        )
        for renderer, dirname, log in [
            ("Canvas", "chess_test", "test_live"),
            ("Chessground", "ground_test", "ground_test"),
            ("连续残局", "line_test", "line_test"),
        ]:
            assert "model digest " + digest in Path(log + ".log").read_text()
            rows = read(dirname)
            continuous = dirname == "line_test"
            if not continuous:
                audit = json.loads(
                    subprocess.check_output(
                        ["node", "board/check_runs.mjs", dirname + "/scores.jsonl"]
                    )
                )
                assert (
                    audit["pairedPuzzles"] == 80
                    and not audit["issues"]
                    and len(rows) == 160
                )
                assert {r["i"] for r in rows} == set(range(440, 520))
                assert all(
                    (r.get("renderer") == "ground") == (dirname == "ground_test")
                    for r in rows
                )
                print(renderer, audit["total"], audit["bothMethodsSuccess"])
                print(
                    "medians ms",
                    statistics.median(r["ms"] for r in rows),
                    statistics.median(sum(r["times"]) for r in rows),
                )
                print(
                    "errors",
                    [
                        (r["i"], r["how"], r["after"]["status"])
                        for r in rows
                        if not r["hit"]
                    ],
                )
            else:
                subprocess.run(
                    ["node", "board/verify_line.mjs", dirname + "/scores.jsonl"],
                    check=True,
                )
            for r in rows:
                a = r["cmd"]
                mode = "拖拽" if r["how"] == "drag" else "两次点击"
                out.writerow(
                    [
                        renderer,
                        r["i"],
                        r["goal"],
                        mode,
                        int(r["sent"]),
                        int(r["hit"]),
                        r["after"]["status"],
                        r["ms"],
                        sum(r["times"]),
                    ]
                )
                points = []
                if r["sent"]:
                    x = r["x"] + a["dx"]
                    y = r["y"] + a["dy"]
                    points = [
                        [round(u / r["w"] * 100, 3), round(v / r["h"] * 100, 3)]
                        for u, v in [(x, y), (x + a["drag"][0], y + a["drag"][1])]
                    ]
                f = Path(dirname) / (r["key"] + ".png")
                data.append(
                    dict(
                        board=renderer,
                        idx=r["i"],
                        goal=r["goal"],
                        mode=mode,
                        points=points,
                        hit=r["hit"],
                        ms=r["ms"],
                        image=b64(f),
                        after=b64(f.with_name(f.stem + "-after.png"))
                        if continuous
                        else None,
                    )
                )
    games = read("games_test")
    assert len(games) == 84 and len(set(r["key"] for r in games)) == 84
    assert all(
        r["hit"] == (r["sent"] and r["after"]["score"] == r["before"]["score"] + 1)
        for r in games
    )
    print(Counter((r["game"], r["negative"], r["hit"], r["sent"]) for r in games))
    template = Path("viewer.html").read_text()
    Path("replay.html").write_text(
        template.replace(
            "/*RECORDS*/[]",
            json.dumps(data, ensure_ascii=False).replace("<", r"\u003c"),
        )
    )


if __name__ == "__main__":
    generate()
