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
    assert m["start_tick"] == 49 and m["span"] >= 72000 and m["wraps"] == 3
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
    runs = [verify(arm) for arm in sys.argv[1:] or ["35", "flash"]]
    if len(runs) == 2:
        assert {k for k in runs[0] if runs[0][k] != runs[1][k]} == {"model", "arm"}
