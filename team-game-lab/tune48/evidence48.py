"""Measure reachable planner choices on archived pixels. No inputs or profile access."""

import hashlib
import json
from collections import Counter

from plan48 import T, fixtures, growth, pairs, signature
from plan48 import planner as team_plan


def aggregate(rows):
    by_arm = {}
    for arm in sorted({r["arm"] for r in rows}):
        a = [r for r in rows if r["arm"] == arm]
        by_arm[arm] = {
            "states": len(a),
            "eligible": sum(bool(r["pairs"]) for r in a),
            "same": sum(r["same"] for r in a),
            "tasks": dict(Counter(r["task"] for r in a)),
        }
    return by_arm


def audit():
    root = fixtures.parent.parent
    out = {}
    for name, folder in [
        ("tutorial", root / "florr-fix/fixtures"),
        ("growth", fixtures),
        ("entry", root / "tune47/florr"),
        ("connection", root / "tune47/connection"),
    ]:
        counts = Counter()
        seen = set()
        inv = set()
        for path in sorted(folder.glob("*.png")):
            if "-craft-" in path.name:
                continue
            counts["files"] += 1
            sha = hashlib.sha256(path.read_bytes()).digest()
            if sha in seen:
                continue
            seen.add(sha)
            counts["distinct"] += 1
            data = growth.read(path)
            if "main" not in data:
                continue
            choices = growth.options(data)
            if data.get("panel") == "talents":
                counts["panel"] += 1
                counts["firstAvailable"] += int("learn" in choices)
                if data.get("lit") and (data.get("points") or 0) > 0:
                    counts["litWithPoints"] += 1
                    counts["litWithLearn"] += int("learn" in choices)
            if not data.get("panel") and data.get("talentButton"):
                counts["visible"] += 1
                counts["offered"] += int("talents" in choices)
                if not data.get("tutorial") and not data.get("lesson"):
                    counts["post"] += 1
                    counts["postOffered"] += int("talents" in choices)
                    counts["suggestCraft"] += int(
                        (team_plan.tier_choices(data, {}, choices) or {}).get(
                            "优先任务"
                        )
                        == "craft"
                    )
            if name == "growth" and "wear" in choices:
                counts["bags"] += 1
                if signature(data) in inv:
                    continue
                inv.add(signature(data))
                counts["states"] += 1
                matches = pairs(data)
                counts["matches"] += int(bool(matches))
                tip = team_plan.tier_choices(data, {}, choices) or {}
                counts["matchesButClose"] += int(
                    bool(matches) and "close" in tip.get("建议", "")
                )
                missed = []
                for card, slot in matches:
                    target = next(c for c in data["bagCards"] if c["id"] == card)
                    record = {
                        "crafted": target["name"],
                        "craftedTier": target["rarity"],
                    }
                    missed.append(team_plan.upgrade_hint(data, record, choices) is None)
                counts["noHintForAny"] += int(bool(missed) and all(missed))
        out[name] = dict(counts)
    out["plans"] = aggregate(
        list(map(json.loads, (T / "decisions.jsonl").read_text().splitlines()))
    )
    (T / "results/planner.json").write_text(json.dumps(out, indent=2) + "\n")
    print(out)


if __name__ == "__main__":
    audit()
