"""Consecutive, anonymized MC receipt windows for local Qwen review."""

import json
from itertools import groupby
from strategy53 import sent
import game_knowledge as kb


def windows(rows):
    def events():
        for r in rows:
            if r.get("game") != "minecraft" or not r.get("roles"):
                continue
            for k, role in r["roles"].items():
                s = r.get("safety", {}).get(k) or {}
                start = r.get("start", {}).get(k)
                valid = (
                    role.get("task") == "play"
                    and role.get("text")
                    and start
                    and start == r.get("end", {}).get(k)
                    and sent(r, k) == 0
                    and not r.get("results", {}).get(k)
                )
                yield (
                    (
                        r.get("scope"),
                        k,
                        role.get("text"),
                        s.get("enemy"),
                        s.get("enemyDirection"),
                    )
                    if valid
                    else None,
                    r,
                )

    for key, group in groupby(events(), key=lambda x: x[0]):
        g = [x[1] for x in group]
        if not key or len(g) < 3:
            continue
        _, k, _, enemy, bearing = key
        win = g[-3:]
        if any("time" not in r for r in win):
            continue
        if not 0 < win[-1]["time"] - win[0]["time"] < 90:
            continue
        records = [
            dict(
                health=r.get("health", {}).get(k),
                distance=(r.get("safety", {}).get(k) or {}).get("enemyDistance"),
            )
            for r in win
        ]
        info = dict(nearby=enemy, bearing=bearing, successive=records)
        yield dict(
            repeat=dict(
                kind="aggregate",
                scope="one receipt window",
                text="本机一次回放，连续三步同一操作目标，输入均为零，位置未变，未见操作回执。"
                + json.dumps(info, ensure_ascii=False),
                focus="仅记录此局面重复空动作和实际结果。不可猜测原因或虚构对策。",
            )
        )


def recent():
    for name in ("actor-turns.previous", "actor-turns.jsonl"):
        p = kb.ROOT / "logs" / name
        if not p.is_file():
            continue
        with p.open("rb") as f:
            f.seek(max(0, p.stat().st_size - 1048576))
            if f.tell():
                f.readline()
            for line in f:
                try:
                    yield json.loads(line)
                except (ValueError, TypeError):
                    continue
