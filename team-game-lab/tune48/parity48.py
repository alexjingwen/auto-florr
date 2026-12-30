"""Recompute all A16 inventory packets using the installed inference class."""

import json
import os
import tempfile
from pathlib import Path

import cv2
import visual_policy44
from florr_actor import draw_cursor
from run44 import V, model


def main():
    t = Path(os.environ["T"])
    images = Path(os.environ["BASE"]) / "live/florr-tier/fixtures"
    root = Path(os.environ["ROOT"])
    assert Path(visual_policy44.__file__).samefile(root / "app/visual_policy44.py")
    V.guard(True)
    policy = visual_policy44.Policy(model().vision.v, root / "training/general44")
    tasks = {
        r["case"]: r["text"]
        for r in map(json.loads, (t / "decisions.jsonl").read_text().splitlines())
        if r["arm"] == "slots"
    }
    stats = {"packets": 0, "same": 0}
    with tempfile.TemporaryDirectory(dir=t) as tmp:
        marked = Path(tmp) / "frame.pointer.png"
        for line in (t / "reach.jsonl").read_text().splitlines():
            r = json.loads(line)
            if r["model"] != "replay44-46-16":
                continue
            image = images / r["case"]
            im = cv2.imread(str(image))
            draw_cursor(im, r["start"])
            assert cv2.imwrite(str(marked), im)
            output = policy.infer([str(image), str(marked)], tasks[r["case"]], True)
            stats["packets"] += 1
            stats["same"] += int(output["action"] == r["action"])
    print(stats)
    (t / "results/parity.json").write_text(json.dumps(stats, indent=2) + "\n")


if __name__ == "__main__":
    main()
