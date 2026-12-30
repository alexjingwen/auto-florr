"""Count planner tasks in one archived interval. Do not copy raw player data."""

import hashlib
import json
import os
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

T = Path(os.environ["T"])
root = Path(os.environ["ROOT"])
app = Path(os.environ["APP"])


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    zone = ZoneInfo("Asia/Shanghai")
    rows = {}
    for p in (root / "logs").glob("actor-turns*"):
        for r in map(json.loads, p.read_text().splitlines()):
            if r.get("game") != "florr" or "roles" not in r:
                continue
            if (
                datetime.fromtimestamp(r["time"], zone).strftime("%Y%m%d%H")
                != "2026123016"
            ):
                continue
            rows[r["time"]] = r["roles"]
    if not rows:
        raise FileNotFoundError("Historical interval no longer retained")
    roles = Counter(x for row in rows.values() for x in row.values())
    files = {
        f: digest(app / f)
        for f in (
            "florr_growth.py",
            "team_plan.py",
            "florr_actor.py",
            "team_live.py",
            "visual_policy44.py",
            "florr_guide.py",
        )
    }
    installed = digest(root / "training/general44/policy.safetensors") == digest(
        Path(os.environ["D"]) / "replay44-46-16.safetensors"
    )
    stats = {
        "rounds": len(rows),
        "tasks": dict(roles),
        "sources_sha256": files,
        "installed_a16": installed,
    }
    (T / "results/history.json").write_text(json.dumps(stats, indent=2) + "\n")


if __name__ == "__main__":
    main()
