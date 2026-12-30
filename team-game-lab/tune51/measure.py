"""Summarize continuous combat windows from paired planning/actor records."""

from recent import get
import sys
import statistics
import time
from pathlib import Path


def summarize(path, logs, window=None, after_last=False):
    rows = list(get(path))
    logs = [
        x
        for f in logs
        if Path(f).is_file()
        for x in get(f)
        if x.get("game") == "florr" and "packets" in x and x["time"] >= rows[0]["t"] - 2
    ]
    if after_last:
        last = max(
            (
                x["t"]
                for x in rows
                if x["op"] == "equipped" and x.get("status") == "confirmed"
            ),
            default=0,
        )
        rows = [x for x in rows if x["t"] > last]
    segments = []
    pending = None
    new = True
    for r in rows:
        if r["op"] == "roster" or r["phase"] != "engage":
            new = True
            pending = None
        if r["op"] == "battle" and r["phase"] == "engage":
            pending = r
        if r["op"] == "acted" and pending:
            log = min(logs, key=lambda x: abs(x["time"] - r["t"]), default=None)
            if log and abs(log["time"] - r["t"]) < 0.8:
                if new or pending["t"] - segments[-1][-1][1]["time"] > 12:
                    segments.append([])
                new = False
                segments[-1].append((pending, log))
            pending = None
    for seq in segments:
        if window:
            for i in range(0, len(seq) - window + 1, window):
                yield metrics(seq[i : i + window])
        else:
            yield metrics(seq)


def metrics(seq):
    xp = [r["xp"] for r, l in seq if r.get("xp") is not None]
    hp = [r["risk"]["hp"] for r, l in seq if r["risk"].get("hp") is not None]
    moved = empty = attack = sent = missing = bars = 0
    late = []
    for r, l in seq:
        k = r["role"]
        p = l["packets"].get(k)
        a = l["inputs"].get(k)
        missing += not p
        empty += bool(
            p and not (p["dx"] or p["dy"] or any(p["keys"]) or p.get("wheel"))
        )
        if isinstance(a, dict):
            sent += 1
            moved += bool(a["dx"] or a["dy"])
            attack += any("LB" in key or "Space" in key for key in a["keys"])
        bars += bool(r["risk"].get("bars"))
        t = l.get("decoding", {}).get(k, {}).get("seconds")
        if t is not None:
            late.append(t)
    return dict(
        start=time.strftime("%H:%M:%S", time.localtime(seq[0][0]["t"])),
        seconds=round(seq[-1][1]["time"] - seq[0][0]["t"], 1),
        turns=len(seq),
        empty=empty,
        missing=missing,
        sent=sent,
        moved=moved,
        attack=attack,
        bars=bars,
        minHP=min(hp, default=""),
        sceneChange=sum(
            (l.get("terrainChange", {}).get(r["role"]) or 0) >= 0.025 for r, l in seq
        ),
        urgent=sum(bool(r["goal"].get("urgent")) for r, l in seq),
        firstXP=xp[0] if xp else None,
        lastXP=xp[-1] if xp else None,
        median_s=round(statistics.median(late), 3) if late else None,
        main=seq[0][0].get("main"),
    )


if __name__ == "__main__":
    import argparse
    import csv

    parser = argparse.ArgumentParser()
    parser.add_argument("events")
    parser.add_argument("logs", nargs="+")
    parser.add_argument("--window", type=int)
    parser.add_argument("--after-last", action="store_true")
    args = parser.parse_args()
    out = list(summarize(args.events, args.logs, args.window, args.after_last))
    if out:
        writer = csv.DictWriter(
            sys.stdout, fieldnames=list(out[0]), lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(out)
