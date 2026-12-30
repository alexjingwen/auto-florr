"""Diagnostic replay on unseen command records and sequestered panel scenes."""

import json
from collections import Counter
import numpy as np
from run44 import model, parse_action
from learn44 import Candidate, gesture, click_reward
from final44 import features_at
from report47 import T, lines, write

tags = list(json.loads((T / "results/probe.json").read_text()))
policy = Candidate(model(), tags)
counts = {k: Counter() for k in tags}


def dec(r):
    return policy.decode(*features_at(r["features"]), r["goal"])


for r in lines("command_check.jsonl"):
    for tag, v in dec(r).items():
        counts[tag]["commands"] += int(parse_action(v) == r["target"])
for r in lines("joint.jsonl"):
    if r["split"] != "eval":
        continue
    if r["source"] == "replay":
        ref = next(
            q
            for q in lines("history/events.jsonl")
            if q["i"] == int(r["id"].split("/")[-1])
        )
        for tag, v in dec(r).items():
            a = parse_action(v)
            end = np.array(r["start"]) + [a["mouse"][u] for u in ["dx", "dy"]]
            counts[tag]["florr_n"] += 1
            counts[tag]["florr"] += int(
                ref["command_match"]
                and a["keys_33ms"] == gesture("LB")
                and click_reward(end, ref["region"]) == 1
            )
    elif r["game"] == "cabinet":
        for tag, v in dec(r).items():
            counts[tag]["panel_n"] += 1
            counts[tag]["panel_same"] += int(parse_action(v) == r["action"])
for tag in tags:
    for key in ["commands", "panel_same", "panel_n", "florr_n", "florr"]:
        counts[tag][key] += 0
write("heldout", [dict(model=tag, **c) for tag, c in counts.items()])
print(
    {
        tag: dict(c)
        for tag, c in counts.items()
        if tag.endswith("48") or tag.endswith("46-16")
    }
)
