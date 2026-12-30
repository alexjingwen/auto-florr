"""Rescore 24 policies on actual A16 observations with the exact commander utterances."""

import hashlib
import json
import os
from collections import Counter
from pathlib import Path

import cv2
from learn44 import Candidate, V
from precision44 import Precision
from run44 import draw_cursor, is_idle, model, parse_action

from metrics48 import P, T, lines, table


def main():
    tags = list(json.loads((P / "probe.json").read_text()))
    actor = Candidate(model(), tags)
    reference = tags[0]
    assert reference == "replay44-46-16"
    vision = Precision(actor)
    train = {r["sha"] for r in lines(Path(os.environ["LAST"]) / "full_fit.jsonl")}
    counts = {tag: Counter() for tag in tags}
    for run in ["paired", "validation"]:
        folder = T / run
        rows = lines(folder / "inputs.jsonl")
        commands = lines(folder / "joint_plans.jsonl")
        raw = lines(folder / "trace.jsonl")
        n = 0
        for e in lines(folder / "events.jsonl"):
            for step in e["steps"]:
                i = n
                n += 1
                if e["model"] != reference:
                    continue
                V.guard()
                p = folder / f"{i}.png"
                sha = hashlib.sha256(p.read_bytes()).hexdigest()
                im = cv2.imread(str(p))
                marked = im.copy()
                draw_cursor(marked, rows[i]["start"])
                f = vision.features(im, marked)
                prompt = commands[i]["goal"]
                dec = actor.decode(*f, prompt)
                a0 = parse_action(raw[i]["raw"][reference])
                assert parse_action(dec[reference]) == a0
                control = (
                    actor.decode(*f, "等待") if e["wait"] and step == "misfire" else {}
                )
                for tag, a in dec.items():
                    packet = parse_action(a)
                    c = counts[tag]
                    c["steps"] += 1
                    c["fit_overlap"] += int(sha in train)
                    c["same"] += int(packet == a0)
                    if e["wait"]:
                        c["wait_n"] += 1
                        c["misfire"] += int(not is_idle(packet))
                        if control:
                            c["miss_case_active"] += int(not is_idle(packet))
                            c["with_wait_misfire"] += int(
                                not is_idle(parse_action(control[tag]))
                            )
                    else:
                        c["active_n"] += 1
                        c["idle"] += int(is_idle(packet))
                        if step == "score":
                            c["scored_n"] += 1
                            c["scored_same"] += int(packet == a0)
        assert n == len(rows)
    table("fresh", [dict(model=k, **c) for k, c in counts.items()])


if __name__ == "__main__":
    main()
