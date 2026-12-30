"""Read-only assessment of the current MC worker's protection loop."""

from pathlib import Path
import sys
import json
import statistics
import datetime as dt
import team_mc


def stamp(n):
    return dt.datetime.fromtimestamp(n).strftime("%Y-%m-%d %H:%M:%S")


def audit(logs):
    rows = []
    for f in logs:
        if not f.exists():
            continue
        for line in f.open():
            if "minecraft" not in line:
                continue
            try:
                a = json.loads(line)
            except ValueError:
                continue
            if a.get("game") == "minecraft" and a.get("scope"):
                rows.append(a)
    if not rows:
        return {}
    scope = rows[-1]["scope"]
    rows = [a for a in rows if a["scope"] == scope]
    waiting = []
    for a in reversed(rows):
        if not a.get("shelter"):
            break
        waiting.append(a)
    if not waiting:
        return dict(last=stamp(rows[-1]["time"]), held=False)
    sample = waiting[0]["shelter"]
    result = dict(
        start=stamp(waiting[-1]["time"]), last=stamp(waiting[0]["time"]), n=len(waiting)
    )
    if len(waiting) > 1:
        result["median_seconds"] = round(
            statistics.median(
                a["time"] - b["time"] for a, b in zip(waiting, waiting[1:])
            ),
            2,
        )
    for k, data in sample.items():
        clear = dict(
            data,
            safety=dict(
                data["safety"], night=False, enemy=None, wet=False, escaping=False
            ),
        )
        states = [a["shelter"][k] for a in waiting if k in a["shelter"]]
        vals = lambda x: len({json.dumps(i.get(x)) for i in states})
        result[k] = dict(
            health=data["health"],
            food=data["food"],
            inventory=data["inventory"],
            changes_possible={x: vals(x) > 1 for x in ("health", "food", "inventory")},
            safety=data["safety"],
            day_no_enemy=sum(
                not s["safety"]["night"] and s["safety"].get("enemy") is None
                for s in states
            ),
            held=team_mc.one_hit_exposed(data),
            held_if_clear=team_mc.shelter_now(
                {k: clear}, team_mc.emergency_roles({k: clear})
            ),
        )
    return result


if __name__ == "__main__":
    print(json.dumps(audit(map(Path, sys.argv[1:])), ensure_ascii=False))
