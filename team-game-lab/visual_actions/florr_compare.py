"""Offline diagnostic on selected historical frames only. Never dispatch input."""

import json
import sys
from collections import Counter
from pathlib import Path

import cv2

from link_model import Actor, button_actor, florr_actor, guard

import team_vision


def compare(gate=None):
    records = json.loads(Path("florr.json").read_text())[-24:]
    if not records:
        raise RuntimeError("No local historical validation frames")
    a = Actor("link.safetensors", gate)
    result = Counter()
    for r in records:
        guard()
        f = Path(r["file"])
        im = cv2.imread(str(f))
        meta = json.loads(f.with_name("sample.json").read_text())
        obj = meta["objective"]
        task = obj["task"]
        state = {"enter": "lobby", "ack": "offline", "recover": "unknown"}[task]
        receipt = meta["receipt"]
        x = receipt["cursor"][0] - receipt["dx"]
        y = receipt["cursor"][1] - receipt["dy"]
        proposed = a(im, im, "点击" + r["label"])
        baseline = team_vision.packet(button_actor.propose(a.v, str(f), r["label"]))
        # Counterfactual commands on the same frames, with no confirmed matching button.
        for other, (intent, phase) in {
            "开始": ("enter", "lobby"),
            "确定": ("ack", "offline"),
            "继续": ("recover", "unknown"),
        }.items():
            if other == r["label"] or florr_actor.named_control(
                im, intent, phase, other
            ):
                continue
            result["other_queries"] += 1
            if a(im, im, "点击" + other)["act"]:
                result["candidate_other_proposals"] += 1
            if button_actor.propose(a.v, str(f), other):
                result["installed_other_proposals"] += 1
        ctrl = florr_actor.named_control(im, task, state, obj["text"])
        if not ctrl:
            result["unscorable"] += 1
            continue
        _, left, top, w, h = ctrl
        result["scorable"] += 1
        for name, cmd in [("candidate", proposed), ("installed", baseline)]:
            if not cmd or not cmd.get("act", True):
                status = "abstain"
            else:
                status = (
                    "inside"
                    if left <= x + cmd["dx"] < left + w
                    and top <= y + cmd["dy"] < top + h
                    else "outside"
                )
            result[name + "_" + status] += 1
    print(json.dumps(dict(result)))


if __name__ == "__main__":
    compare(*sys.argv[1:])
