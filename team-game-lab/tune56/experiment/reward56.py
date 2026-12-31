"""Outcome utility on actual branch receipts, independent of input key choices."""

import math


def clip(x, a=-1.0, b=1.0):
    return max(a, min(b, x))


def score(row):
    if "parts" in row:
        # Score the whole trajectory and count each death once. Do not earn positive
        # survival points for terminal states reached by respawning.
        deaths = row["deaths"]
        value = sum(score(step) + step["deaths"] for step in row["parts"])
        return round(-deaths + clip(value, -0.9, 0.9), 6)
    a, b = row["start"], row["end"]
    deaths = row["deaths"]
    hp = 0 if deaths else (b["hp"] - a["hp"]) / 20
    equip = clip(
        len(b["gear"])
        - len(a["gear"])
        + 0.4 * (b["stock"] - a["stock"])
        + 0.25 * (b["tier"] - a["tier"])
    )
    # Only discount the cost when a declared conversion actually succeeded.
    converted = row.get("kind") == "craft" and row["ok"]
    wood = row["gain"]
    inventory = (
        0.20 * clip(wood) if wood >= 0 else (0.025 if converted else 0.12) * clip(wood)
    )
    progress = 0.22 * int(row["confirmed"]) + 0.18 * equip + inventory
    # No credit for a health reset, movement alone, clicks, targeting or knowledge IDs.
    survival = 0.30 * hp + 0.10 * int(row["clear"] and not deaths)
    empty = bool(row["stagnant"] and row.get("kind") != "wait")
    # Missing target, invalid action, no movement/input or stock change. If a
    # valid receipt arrived, a quiet observation is not automatically a failure.
    invalid = 0.24 * int(empty)
    return round(-deaths + clip(progress + survival - invalid, -0.9, 0.9), 6)
