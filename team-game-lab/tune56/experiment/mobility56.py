"""Private observations to coordinate-free stationary episodes. Run next to track.py outputs."""

import csv, json, math, sys
from pathlib import Path
import track, score56


def export(out):
    steps = score56.read(out / "steps.csv")
    events = score56.read(out / "events.csv")
    rr = track.read()
    a = track.boundaries(rr)
    rr = rr[a[0] : a[3]]
    assert len(rr) == len(steps)
    period = score56.read(out / "boundaries.csv")
    deaths = [x["seconds"] for x in events if x["event"] == "death"]

    def pos(r):
        return tuple(r["end"]["A"][k] for k in ("x", "y", "z"))

    slots = sum(any("放置后余0" in text for text in r["available"]["A"]) for r in rr)
    reports = []
    episodes = []
    for j in range(3):
        left, right = [period[k]["seconds"] for k in (j * 2, j * 2 + 2)]
        ids = [i for i, x in enumerate(steps) if left <= x["seconds"] < right]
        old = ids[0]
        anchor = old
        intervals = []
        for i in ids:
            t = steps[i]["seconds"]
            s = steps[old]["seconds"]
            reset = (
                any(s < d <= t for d in deaths)
                or (rr[i]["results"].get("A") or {}).get("status") == "respawned"
            )
            if reset or math.dist(pos(rr[anchor]), pos(rr[i])) > 1:
                intervals.append((anchor, old))
                anchor = i
            old = i
        intervals.append((anchor, old))

        def aggregate(a, b):
            seq = rr[a : b + 1]
            return dict(
                cycle=j + 1,
                first=a + 1,
                last=b + 1,
                seconds=round(steps[b]["seconds"] - steps[a]["seconds"], 3),
                max_radius=round(max(math.dist(pos(rr[a]), pos(r)) for r in seq), 4),
                steps=len(seq),
                with_input=sum(x["input"] for x in steps[a : b + 1]),
                blocked_sight=sum(
                    bool(r["safety"]["A"].get("enemyRayBlocked")) for r in seq
                ),
                delegated=sum(x["action"] == "delegated" for x in steps[a : b + 1]),
                min_hp=round(min(r["health"]["A"] for r in seq), 2),
                max_hp=round(max(r["health"]["A"] for r in seq), 2),
            )

        spans = [aggregate(a, b) for a, b in intervals]
        long = [x for x in spans if x["seconds"] >= 60]
        episodes.extend(long)
        reports.append(
            dict(
                cycle=j + 1,
                span_seconds=round(right - left, 2),
                longest=max(s["seconds"] for s in spans),
                stationary_sum=round(sum(x["seconds"] for x in long), 2),
                count=len(long),
            )
        )
    doc = dict(
        steps=len(rr), immediate_placement=slots, summaries=reports, episodes=episodes
    )
    (out / "mobility.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    )
    print(slots, [(r["longest"], r["stationary_sum"]) for r in reports])


if __name__ == "__main__":
    export(Path("results"))
