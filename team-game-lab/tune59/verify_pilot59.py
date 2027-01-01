"""Verify the additional, shorter trials without pooling them with the main results."""

import json
from pathlib import Path
import csv

root = Path(__file__).resolve().parent / "results"
data = json.loads((root / "pilot.json").read_text())
assert len(data) == 2
a, b = [x["identity"] for x in data]
assert {k for k in a if a[k] != b[k]} == {"model", "arm"}
for x in data:
    m = x["identity"]
    label = "c" + m["arm"]
    old = json.loads((root / ("summary-" + label + ".json")).read_text())
    assert (
        m["start"] == old["identity"]["start"] and m["seed"] == old["identity"]["seed"]
    )
    assert (
        m["mission"] == old["identity"]["mission"]
        and m["knowledge"] == old["identity"]["knowledge"]
    )
    assert x["span"] >= m["goal"] == 12000 and abs(x["span"] / x["seconds"] - 20) < 0.5
    steps = x["steps"]
    with (root / ("steps-" + label + ".csv")).open() as f:
        original = list(csv.DictReader(f))
    assert all(
        int(original[r["i"] - 1]["table_place_ack"]) == r["deployed"]
        for r in x["baseline_table_placements"]
    )
    assert all(not z["ok"] for z in x["baseline_table_placements"] if z["same_support"])
    assert x["requests"] == len(steps) and x["thinking"] == sum(
        y["thinking"] for y in steps
    )
    assert all(
        y["until"] <= 12000 and (y["attempt"] != "executed" or y["thinking"])
        for y in steps
    )
    assert all(y["i"] == i + 1 for i, y in enumerate(steps))
    evidence = [
        z for z in x["craft_evidence"] if z["item"] == "stone_pickaxe" and z["verified"]
    ]
    if evidence:
        ev = evidence[0]
        assert ev["ack"] and ev["same_life"] and steps[ev["step"] - 1]["ok"]
        assert ev["after"]["stone_pickaxe"] - ev["before"]["stone_pickaxe"] >= 1
        assert ev["cost"] and all(
            ev["before"][k] - ev["after"][k] >= v > 0 for k, v in ev["cost"].items()
        )
        assert x["stages"]["first_stone_pick"] == [ev["step"], ev["until"] / 20]
    print(
        label,
        "same support",
        [(q["i"], q["sneak"], q["deployed"]) for q in steps if q["same_support"]],
        "stone pick",
        x["stages"]["first_stone_pick"],
    )
