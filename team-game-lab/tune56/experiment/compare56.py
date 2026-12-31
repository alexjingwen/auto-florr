"""Recompute on-time exposure, adjacent deaths and confirmed wood rates."""

import json, sys
from pathlib import Path


def report(directory):
    z = json.loads((directory / "summary.json").read_text())
    out = {}
    for section in ("day", "night", "whole"):
        samples = [row[section] for row in z["cycles"]]
        v = {
            k: sum(r[k] for r in samples)
            for k in (
                "online",
                "seconds",
                "deaths",
                "repeat_deaths_30s",
                "far_positive",
                "far_attempts",
                "steps",
                "wait",
                "actor_packets",
                "empty_packets",
                "no_input",
            )
        }
        v["per_10_online_min"] = round(v["deaths"] * 600 / v["online"], 3)
        v["repeat_per_10_online_min"] = round(
            v["repeat_deaths_30s"] * 600 / v["online"], 3
        )
        v["wood_pct"] = (
            round(v["far_positive"] * 100 / v["far_attempts"], 2)
            if v["far_attempts"]
            else None
        )
        v["empty_pct"] = (
            round(v["empty_packets"] * 100 / v["actor_packets"], 2)
            if v["actor_packets"]
            else None
        )
        v["no_input_pct"] = round(v["no_input"] * 100 / v["steps"], 2)
        out[section] = v
    return out


if __name__ == "__main__":
    print(
        json.dumps(
            {
                tag: report(Path(src))
                for tag, src in zip(["55", "56"], sys.argv[1:], strict=True)
            },
            indent=2,
            sort_keys=True,
            allow_nan=False,
        )
    )
