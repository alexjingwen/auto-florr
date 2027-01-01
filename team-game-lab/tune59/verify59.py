"""Recompute visible totals from the published per-decision file using only the standard library."""

from pathlib import Path
import csv, json, statistics, math, sys, hashlib
from collections import Counter


def percentile(values):
    x = sorted(values)
    return [round(statistics.median(x), 3), round(x[math.ceil(0.95 * len(x)) - 1], 3)]


def verify(arm):
    root = Path(__file__).resolve().parent
    d = root / "results"
    m = json.loads((d / ("summary-" + arm + ".json")).read_text())
    with (d / ("steps-" + arm + ".csv")).open() as f:
        rows = list(csv.DictReader(f))
    assert [int(r["step"]) for r in rows] == list(range(1, m["requests"] + 1))
    assert (
        m["start_tick"] == m["identity"]["tick"]
        and m["span"] >= 72000
        and m["wraps"] == 3
    )
    assert m["end_tick"] == (m["span"] + m["start_tick"]) % 24000
    assert all(
        int(x["observed_tick"])
        <= int(x["dispatch_tick"])
        <= int(x["feedback_tick"])
        <= 72000
        for x in rows
    )
    assert all(
        x["status"] != "executed" or (x["think"] == "1" and x["valid"] == "1")
        for x in rows
    )
    assert Counter(x["status"] for x in rows) == m["statuses"]
    for data, batch in [(m, rows)] + [
        (s, [x for x in rows if int(x["day"]) == s["day"]]) for s in m["cycles"]
    ]:
        for key, metric in [
            ("valid", "valid"),
            ("thinking", "think"),
            ("wood", "wood_added"),
            ("wood_receipts", "wood_confirmed"),
            ("opportunities", "far_available"),
            ("productive", "gain"),
        ]:
            assert data[key] == sum(int(x[metric]) for x in batch), key
        assert data["requests"] == len(batch)
        far = [
            x
            for x in batch
            if x["kind"] == "gather"
            and x["item"].endswith(("_log", "_stem"))
            and float(x["distance"]) >= 10
            and x["status"] == "executed"
        ]
        assert len(far) == data["far"] and data["far_confirmed"] == sum(
            int(x["wood_confirmed"]) for x in far
        )
        assert data["executed"] == sum(x["status"] == "executed" for x in batch)
        if data["answered"] == len(batch):
            assert (
                percentile([int(x["response_ms"]) / 1000 for x in batch])
                == data["response_s"]
            )
    assert m["verified_response_s"] == percentile(
        [
            int(x["response_ms"]) / 1000
            for x in rows
            if x["think"] == "1" and x["valid"] == "1"
        ]
    )
    g = [0] + [int(x["feedback_tick"]) for x in rows if int(x["gain"])] + [72000]
    assert m["longest_no_gain_s"] == round(max(b - a for a, b in zip(g, g[1:])) / 20, 2)
    assert m["deaths"] == sum(x["deaths"] for x in m["cycles"])
    assert m["deaths"] == len(m["death_events"])
    assert m["loop_outcomes"] == Counter(x["outcome"] for x in m["loops"])
    assert (
        m["identity"]["mission"]
        == hashlib.sha256((root / "mission.txt").read_bytes()).hexdigest()
    )
    u = m["stages"]
    assert u["table_place_ack"] == sum(int(x["table_place_ack"]) for x in rows)
    assert u["table_place_debit"] == sum(int(x["table_place_debit"]) for x in rows)
    assert u["cobble_gathered"] == sum(int(x["cobble_added"]) for x in rows)
    assert u["stone_gathers"] == sum(
        x["status"] == "executed" and x["kind"] == "gather" and x["item"] == "stone"
        for x in rows
    )
    assert len(m["recovery"]) == m["deaths"]
    assert u["wood_available"] == sum(int(x["wood_offered"]) for x in rows)
    assert m["wood_attempts"] == u["wood_selected"]
    assert u["visual"] == m["vision_choices"] == sum(int(x["visual"]) for x in rows)
    assert (
        u["visual_no_input"]
        == m["idle_visits"]
        == sum(x["visual"] == "1" and x["inputs"] == "0" for x in rows)
    )
    assert u["iron_resource_obs"] == sum(int(x["iron_resource"]) for x in rows)
    assert u["dirt_gravel"] == sum(int(x["gravel_or_dirt"]) for x in rows)
    assert u["stone_pick_offers"] == sum(int(x["stone_pick_offer"]) for x in rows)
    for key in [
        "crafted",
        "already",
        "ore_offer",
        "raw_iron",
        "ingots",
        "iron_gear_offer",
    ]:
        k = {
            "crafted": "verified_craft",
            "already": "recraft",
            "ore_offer": "iron_mine_offers",
            "raw_iron": "raw_gains",
            "ingots": "ingot_gains",
            "iron_gear_offer": "metal_offers",
        }[key]
        assert u[k] == sum(int(x[key]) for x in rows)
    assert Counter(x["item"] for x in rows if int(x["crafted"])) == u["made"]
    assert u["iron_worn"] == max(int(x["iron_worn"]) for x in rows)
    assert not m["preexisting_pick"] and not set(m["initial_gear"].values()) & {
        "iron_chestplate",
        "iron_helmet",
        "iron_boots",
        "iron_leggings",
    }
    assert len(m["craft_evidence"]) == sum(x["kind"] == "craft" for x in rows)
    for ev in m["craft_evidence"]:
        x = rows[ev["step"] - 1]
        assert (
            x["kind"] == "craft"
            and x["item"] == ev["item"]
            and int(x["feedback_tick"]) == ev["until"]
        )
        proof = (
            ev["ack"]
            and ev["same_life"]
            and x["status"] == "executed"
            and x["ok"] == "1"
            and int(x["inputs"]) > 0
            and bool(ev["cost"])
            and all(
                ev["before"][k] - ev["after"][k] >= v > 0 for k, v in ev["cost"].items()
            )
            and ev["after"][ev["item"]] - ev["before"][ev["item"]] >= ev["quantity"] > 0
        )
        assert ev["exact_cost"] == all(
            ev["before"][k] - ev["after"][k] == v for k, v in ev["cost"].items()
        )
        assert bool(proof) == ev["verified"] == bool(int(x["crafted"]))
    for k, name in [
        ("first_wood_pick", "wooden_pickaxe"),
        ("first_stone_pick", "stone_pickaxe"),
        ("first_furnace", "furnace"),
    ]:
        first = next(
            (
                [ev["step"], round(ev["until"] / 20, 2)]
                for ev in m["craft_evidence"]
                if ev["verified"] and ev["item"] == name
            ),
            None,
        )
        assert u[k] == first
    assert u["backend_verified"] == percentile(
        [int(x["service_ms"]) / 1000 for x in rows if x["valid"] == "1"]
    )
    print(
        arm,
        "verified",
        len(rows),
        "decisions",
        m["wood"],
        "logs",
        m["deaths"],
        "deaths",
    )
    return m["identity"]


if __name__ == "__main__":
    runs = [
        verify(arm)
        for arm in sys.argv[1:] or [w + a for w in "abc" for a in ("35", "flash")]
    ]
    for case in "abc":
        pair = [m for m in runs if m["scenario"] == case]
        if len(pair) == 2:
            assert {k for k in pair[0] if pair[0][k] != pair[1][k]} == {"model", "arm"}
    if len(runs) == 6:
        assert len({r["seed"] for r in runs}) == 3
