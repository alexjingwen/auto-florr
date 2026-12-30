"""One row per window. Assign results by decision time, including in-flight turns."""

import os
import json
import statistics
import cv2
from team_live import experience_width
import collections
from pathlib import Path
from score49 import save

X = Path(os.environ["X"])


def read(p):
    for line in p.open():
        try:
            yield json.loads(line)
        except ValueError:
            pass


def summarize():
    rows = list(read(X / "events.jsonl"))
    applied = next((r["t"] for r in rows if r["op"] == "talentApplied"), float("inf"))
    root = Path(os.environ["ROOT"]) / "logs"
    local = X / "actor_local.jsonl"
    sources = (
        [local]
        if local.is_file()
        else [root / "actor-turns.previous", root / "actor-turns.jsonl"]
    )
    logs = [
        r
        for source in sources
        if source.exists()
        for r in read(source)
        if r.get("game") == "florr" and rows[0]["t"] < r["time"] < rows[-1]["t"] + 10
    ]
    samples = collections.defaultdict(list)
    for i, r in enumerate(rows):
        if r["op"] != "battle":
            continue
        act = next((v for v in rows[i + 1 :] if v["op"] in ["acted", "battle"]), None)
        if not act or act["op"] != "acted":
            continue
        path = X / "frames" / r["file"]
        if path.is_file():
            r["xp"] = experience_width(cv2.imread(str(path)))
        label = r["phase"]
        if label == "observe":
            label = (
                rows[i - 1]["phase"]
                if rows[i - 1]["phase"] != "observe"
                else next(v["phase"] for v in reversed(rows[:i]) if v["op"] == "battle")
            )
        if label == "after" and r["t"] > applied:
            label = "talent"
        if label == "after":
            label = "equipment"
        log = min(logs, key=lambda v: abs(v["time"] - act["t"]))
        if abs(log["time"] - act["t"]) > 0.7:
            raise ValueError(
                "Unmatched actor receipt. Restore archived logs for the complete window."
            )
        samples[label].append((r, log))
    for label, seq in samples.items():
        xp = [r["xp"] for r, l in seq if r.get("xp") is not None]
        hp = [r["risk"]["hp"] for r, l in seq if r["risk"].get("hp") is not None]
        zero = missing = moved = damaged = fight = sent = urgent = attack = 0
        change = []
        lags = []
        streak = worst = 0
        for r, l in seq:
            k = r["role"]
            p = l["packets"].get(k)
            missing += not p
            zero += bool(
                p and not (p["dx"] or p["dy"] or any(p["keys"]) or p.get("wheel"))
            )
            a = l["inputs"].get(k)
            sent += isinstance(a, dict)
            if isinstance(a, dict):
                moved += bool(a["dx"] or a["dy"])
                attack += any("LB" in row or "Space" in row for row in a["keys"])
            damaged += bool(r["risk"].get("bars"))
            urgent += bool(l.get("urgent"))
            fight += r["goal"].get("intent") == "fight"
            c = l.get("terrainChange", {}).get(k)
            if c is not None:
                change.append(c)
                streak = streak + 1 if c < 0.025 else 0
                worst = max(streak, worst)
            d = l.get("decoding", {}).get(k, {}).get("seconds")
            if d is not None:
                lags.append(d)
        elapsed = seq[-1][1]["time"] - seq[0][0]["t"]
        yield dict(
            window=label,
            seconds=round(elapsed, 1),
            turns=len(seq),
            empty=zero,
            missing=missing,
            sent=sent,
            moved=moved,
            attack=attack,
            fight=fight,
            urgent=urgent,
            bars=damaged,
            minHP=min(hp, default=""),
            firstXP=xp[0],
            lastXP=xp[-1],
            maxXP=max(xp),
            scene_change=sum(x >= 0.025 for x in change),
            compared=len(change),
            longest_static=worst,
            median_actor_s=round(statistics.median(lags), 3) if lags else "",
        )


if __name__ == "__main__":
    rows = list(summarize())
    save(X / "windows.csv", rows)
    print((X / "windows.csv").read_text())
