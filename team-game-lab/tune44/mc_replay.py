"""Diagnostic only. Original observations cannot measure counterfactual world changes."""

import json, csv
from collections import Counter
from pathlib import Path
import numpy as np
from run44 import D, model, is_idle, parse_action
from learn44 import Candidate


def main():
    m = model()
    policies = [
        m,
        Candidate(
            m,
            [
                "balance44-22",
                "replay44-22",
                *[
                    f"replay44-{tag}-{k}"
                    for tag in ("pref", "anchor")
                    for k in (8, 16, 24, 32)
                ],
            ],
        ),
    ]
    data = []
    for i in range(1, 15):
        folder = D / f"mc{i}"
        counts = {}
        for r in map(json.loads, (folder / "events.jsonl").read_text().splitlines()):
            with np.load(folder / f"{r['i']}.npz") as f:
                for policy in policies:
                    for tag, raw in policy.decode(
                        f["off"], f["conf"], f["z"], r["goal"]
                    ).items():
                        a = parse_action(raw)
                        c = counts.setdefault(tag, Counter())
                        c["packets"] += 1
                        c["empty"] += int(is_idle(a))
                        mouse = a["mouse"]
                        c["unfocused_lb"] += int(
                            r["before"]["cursor"] is None
                            and not (mouse["dx"] or mouse["dy"])
                            and any("LB" in sl for sl in a["keys_33ms"])
                        )
                        valid = any(
                            b.get("lb") == "press"
                            and b.get("block") in ("dirt", "grass_block")
                            for b in r["receipt"]["applied"]
                        )
                        c["dirt_press_reference"] += int(valid)
                        c["dirt_press_retained"] += int(
                            valid
                            and not (mouse["dx"] or mouse["dy"])
                            and all("LB" in sl for sl in a["keys_33ms"])
                        )
                        if tag == "transfer43" and i <= 2:
                            assert a == r["action"]
        for tag, c in counts.items():
            data.append(dict(trial=i, model=tag, **c))
    with (Path(__file__).resolve().parent / "results/mc_replay.csv").open(
        "w", newline=""
    ) as f:
        w = csv.DictWriter(f, fieldnames=data[0].keys(), lineterminator="\n")
        w.writeheader()
        w.writerows(data)


if __name__ == "__main__":
    main()
