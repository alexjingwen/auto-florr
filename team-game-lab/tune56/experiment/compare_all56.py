"""Cross-run descriptive comparison. Every count is derived from the exported records."""

from pathlib import Path
import collections, json, sys, csv


def compare(folder):
    data = json.loads((folder / "summary.json").read_text())
    t = data["total"]
    cycles = data["cycles"]
    with (folder / "steps.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == t["steps"]

    def stats(k):
        lives = [r[k] for r in cycles]
        seconds = sum(x["online"] for x in lives)
        deaths = sum(x["deaths"] for x in lives)
        repeat = sum(x["repeat_deaths_30s"] for x in lives)
        return dict(
            online=round(seconds, 3),
            deaths=deaths,
            repeats=repeat,
            death_rate=round(600 * deaths / seconds, 2),
            repeat_rate=round(600 * repeat / seconds, 2),
        )

    def div(k, j):
        return round(100 * t[k] / t[j], 2) if t[j] else None

    reports = {
        k: t.get(k)
        for k in (
            "online_percent",
            "steps",
            "errors",
            "plans",
            "planner56",
            "fallback56",
            "shifted56",
            "planner_median",
            "planner_p95",
            "max_step_gap",
            "empty_packets",
            "actor_packets",
            "no_input",
            "wait",
            "full",
            "max_armor",
            "iron_peak",
            "ore_peak",
            "craft_gain",
            "craft_attempts",
            "craft_false_positive",
            "far_attempts",
            "far_positive",
            "far_found",
            "far_found_positive",
            "far_quantity",
            "stock_first",
            "stock_last",
            "total_increase",
            "total_decrease",
            "spent_in_craft",
            "spent_in_place",
        )
    }
    reports.update({k: stats(k) for k in ("day", "night", "whole")})
    reports.update(
        empty_pct=div("empty_packets", "actor_packets"),
        no_input_pct=div("no_input", "steps"),
        far_pct=div("far_positive", "far_attempts"),
    )
    if (folder / "mobility.json").is_file():
        raw = json.loads((folder / "mobility.json").read_text())
        reports["stationary_seconds"] = round(
            sum(r["stationary_sum"] for r in raw["summaries"]), 2
        )
        reports["longest_seconds"] = round(
            max(r["longest"] for r in raw["summaries"]), 2
        )
        assert all(r["max_radius"] <= 1.0001 for r in raw["episodes"])
        reports["place_refused"] = sum(
            r["action"] == "place" and r["receipt"] == "server_refused" for r in rows
        )
        reports["cleared"] = sum(
            r["action"] == "clear" and r["receipt"] == "ok" for r in rows
        )
        reports["crafted"] = dict(
            collections.Counter(
                r["item"]
                for r in rows
                if r["action"] == "craft" and float(r["product_delta"]) > 0
            )
        )
    return reports


def aggregate(data):
    runs = [data[k] for k in "ABCD"]
    merged = {
        key: sum(r[key] for r in runs)
        for key in (
            "steps",
            "errors",
            "plans",
            "planner56",
            "fallback56",
            "shifted56",
            "actor_packets",
            "empty_packets",
            "no_input",
            "wait",
            "full",
            "craft_attempts",
            "craft_gain",
            "craft_false_positive",
            "far_attempts",
            "far_positive",
            "far_found",
            "far_found_positive",
            "far_quantity",
            "total_increase",
            "total_decrease",
            "spent_in_place",
            "spent_in_craft",
            "place_refused",
            "cleared",
        )
    }
    for phase in ("night", "day", "whole"):
        totals = {
            k: round(sum(r[phase][k] for r in runs), 3)
            for k in ("online", "deaths", "repeats")
        }
        totals.update(
            death_rate=round(600 * totals["deaths"] / totals["online"], 2),
            repeat_rate=round(600 * totals["repeats"] / totals["online"], 2),
        )
        merged[phase] = totals
    assert (
        merged["whole"]["deaths"] == merged["day"]["deaths"] + merged["night"]["deaths"]
    )
    for key in ("max_armor", "iron_peak", "ore_peak", "longest_seconds"):
        merged[key] = max(r[key] for r in runs)
    for name, n, d in [
        ("far_pct", "far_positive", "far_attempts"),
        ("empty_pct", "empty_packets", "actor_packets"),
        ("no_input_pct", "no_input", "steps"),
    ]:
        merged[name] = round(100 * merged[n] / merged[d], 2) if merged[d] else None
    return merged


if __name__ == "__main__":
    root = (
        Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
    )
    out = {
        k: compare(root / v)
        for k, v in [
            ("55", "../tune55/results"),
            ("A", "results"),
            ("B", "effects"),
            ("C", "recovery"),
            ("D", "context"),
        ]
        if (root / v / "summary.json").is_file()
    }
    if all(k in out for k in "ABCD"):
        out["combined"] = aggregate(out)
    print(
        json.dumps(out, indent=2, ensure_ascii=False, sort_keys=True, allow_nan=False)
    )
