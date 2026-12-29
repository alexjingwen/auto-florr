"""只收录选模之外的浏览器实测。一个关卡种子只保留一种配置。"""

import hashlib, json
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = HERE.parent / "link32"
if not LAB.exists():
    LAB = HERE.parent / "panel_lab"
WORDS = "确定 确认 取消 继续 开始 返回 重试 重连 连接 关闭 退出 暂停 恢复 进入 加入 准备 保存 设置".split()
RUNS = {
    "legacywide": [
        ("clear", 60, 34201),
        ("gate", 60, 34202),
        ("dock", 60, 34203),
        ("echo", 60, 34204),
        ("festival", 60, 34205),
    ],
    "freshwide": [
        (g, 66, 34101 + i)
        for i, g in enumerate(("forge", "fleet", "raid", "cabinet", "harbor", "studio"))
    ],
    "transferwide": [
        (g, 110, 35101 + i) for i, g in enumerate(("harbor", "studio", "orbit"))
    ],
    "orbitwide": [("orbit", 440, 35000)],
    "postwide": [("post", 440, 36000)],
}
WEIGHTS = "42894b30766e1b948109860d9bfb960f687d22e2ce757b105bb49f5a09d99304"


def excludes():
    import numpy as np

    other = HERE.parent / ("link31" if LAB.name == "link32" else "word_lab")
    for folder, names in (
        (
            LAB,
            (
                "batch1",
                "batch2",
                "batch3",
                "batch4",
                "validation",
                "calibration",
                "challenge",
            ),
        ),
        (other, ("oldtrain", "oldvariety", "train", "more")),
    ):
        for name in names:
            with np.load(folder / (name + ".npz"), allow_pickle=False) as data:
                yield from (r[-1] for r in json.loads(str(data["records"])))


def collect():
    if not any((LAB / r).is_dir() for r in RUNS):
        return
    seen = set(excludes())
    for tag, spec in RUNS.items():
        name = LAB / tag / "scores.jsonl"
        if not name.exists():
            continue
        if (LAB / (tag + ".log")).read_text().splitlines()[0] != WEIGHTS:
            raise ValueError("reader changed")
        rows = list(map(json.loads, name.read_text().splitlines()))
        tasks = [(game, seed, i) for game, n, seed in spec for i in range(n)]
        if len(rows) != len(tasks):
            raise ValueError("partial panel run: " + tag)
        for (game, seed, i), r in zip(tasks, rows):
            key = f"{game}-{seed}-{i}"
            missing = i % 6 == 5 if tag == "legacywide" else i % 22 >= 18
            a, b = r["after"], r["before"]
            method = "drag" if game == "dock" else "click"
            sent = r["sent"]
            success = bool(sent and a["method"] == method and a["status"] == "success")
            if not (
                r["key"] == key
                and r["goal"] == b["goal"] == a["goal"]
                and r["goal"] in WORDS
                and r["i"] == i
                and b["round"] == a["round"] == str(i)
                and b["status"] == "ready"
                and r["negative"] == missing
                and r["hit"] == success
                and not (success and missing)
                and sent == r["cmd"]["act"]
                and int(a["score"]) - int(b["score"]) == int(success)
            ):
                raise ValueError("inconsistent receipt " + key)
            img = LAB / tag / (key + ".png")
            digest = hashlib.sha256(img.read_bytes()).hexdigest()
            if digest in seen:
                raise ValueError("panel frame reused")
            seen.add(digest)
            scenario = ("missing_" if missing else "") + method
            ok = not sent if missing else success
            prefix = "live/" if LAB.name == "link32" else "team-game-lab/"
            yield dict(
                id="ui-" + key,
                domain="panels",
                scenario=scenario,
                kind="trace",
                outcome="pass" if ok else "fail",
                digest=digest,
                source=prefix + img.relative_to(HERE.parent).as_posix(),
                detail=dict(
                    game=game,
                    run=tag,
                    model="Glyph32-wide",
                    model_sha256=WEIGHTS,
                    goal=r["goal"],
                    target_present=not missing,
                    gesture=method,
                    sent=sent,
                    score_delta=int(success),
                    training_overlap="excluded",
                    reason="ok" if ok else "wrong" if sent else "miss",
                ),
            )
