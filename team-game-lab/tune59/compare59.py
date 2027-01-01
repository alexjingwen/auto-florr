"""Aggregate completed arms, retaining the per-save denominator. No game code or raw observations needed."""

from collections import Counter
import csv
import json
from pathlib import Path
import statistics
import sys
import verify59

BASE = Path(__file__).resolve().parent / "results"


def pair(w):
    labels = [w + "35", w + "flash"]
    a, b = [verify59.verify(label) for label in labels]
    assert {k for k in a if a[k] != b[k]} == {"model", "arm"}
    assert (
        a["scenario"] == w
        and a["effort"] == "high"
        and a["budget"] == 144
        and a["kb"] == 46
    )
    return labels


def rows(label):
    with (BASE / ("steps-" + label + ".csv")).open() as stream:
        return list(csv.DictReader(stream))


def count(x, key):
    return sum(int(z[key]) for z in x)


def aggregate(labels):
    r = [
        json.loads((BASE / ("summary-" + label + ".json")).read_text())
        for label in labels
    ]
    stage = [x["stages"] for x in r]
    allrows = [x for label in labels for x in rows(label)]
    valid = [x for x in allrows if x["valid"] == "1" and x["think"] == "1"]

    def times(col):
        return verify59.percentile([int(x[col]) / 1000 for x in valid])

    def total(col):
        return sum(x[col] for x in r)

    def saves(col):
        return sum(bool(s[col]) for s in stage)

    def sources(col):
        return sum(s[col] for s in stage)

    def peak(col):
        return max(x["memory"][col] for x in r)

    assert len(valid) == total("valid") and len(allrows) == total("requests")
    return dict(
        saves=len(labels),
        cycles=len(labels) * 3,
        requests=len(allrows),
        verified=len(valid),
        executed=total("executed"),
        thinking=total("thinking"),
        censored=total("censored"),
        not_executed=dict(
            sum((Counter(x["statuses"]) for x in r), Counter())
            - Counter(executed=total("executed"))
        ),
        made_wood_saves=saves("first_wood_pick"),
        made_stone_saves=saves("first_stone_pick"),
        held_stone_saves=saves("first_stone_held"),
        used_stone_saves=saves("first_use_stone"),
        furnace_crafted_saves=saves("first_furnace"),
        furnace_placed_saves=saves("furnace_placed"),
        iron_mine_offers=sources("iron_mine_offers"),
        iron_tool_gaps=sources("iron_tool_gaps"),
        iron_input_offers=sources("iron_input_offers"),
        iron_resource_saves=saves("iron_resource_obs"),
        iron_armor_saves=saves("iron_crafted"),
        iron_equipped_saves=saves("iron_worn"),
        full_iron_saves=sum(s["iron_worn"] == 4 for s in stage),
        wood=total("wood"),
        wood_attempts=total("wood_attempts"),
        far_wood=total("far_units"),
        far_tries=total("far"),
        far_success=total("far_confirmed"),
        far_chances=total("opportunities"),
        deaths=total("deaths"),
        night_deaths=total("night_deaths"),
        repeat_crafts=sources("recraft"),
        idle_visits=total("idle_visits"),
        visual=total("vision_choices"),
        frames=total("frames"),
        idle_frames=total("idle_frames"),
        move_1=sources("visual_move_1"),
        wait=total("waited"),
        dirt_gravel=sources("dirt_gravel"),
        unchanged=total("empty_or_no_change"),
        loops=dict(sum((Counter(x["loop_outcomes"]) for x in r), Counter())),
        response_s=times("response_ms"),
        service_s=times("service_ms"),
        queue_s=round(count(allrows, "queue_ms") / 1000, 3),
        queue_turns=sum(int(x["queue_ms"]) > 100 for x in allrows),
        mean_s=round(statistics.mean(int(x["response_ms"]) for x in valid) / 1000, 3),
        backend_mean_s=round(
            statistics.mean(int(x["service_ms"]) for x in valid) / 1000, 3
        ),
        peak_host_load=peak("peak"),
        peak_wired_gib=peak("wired"),
        peak_pressure=peak("pressure"),
        peak_swap_mib=peak("swap_peak"),
        min_disk_gib=min(x["memory"]["disk_min"] for x in r),
    )


def main(worlds):
    names = [k for case in worlds for k in pair(case)]
    metadata = [
        json.loads((BASE / ("summary-" + n + ".json")).read_text())["identity"]
        for n in names
    ]
    assert len({m["seed"] for m in metadata}) == len(worlds)
    for key in ("app", "code", "knowledge", "mission", "goal", "budget", "effort"):
        assert len({m[key] for m in metadata}) == 1
    data = {k: aggregate([k]) for k in names}
    for model in ("35", "flash"):
        data[model] = aggregate([w + model for w in worlds])
        print(model, data[model])
    if worlds == "abc":
        (BASE / "comparison.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        )


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "abc")
