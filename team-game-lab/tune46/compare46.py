"""Replay the selected A16 trajectories and check whether T5 would have emitted identical packets."""

from dataset46 import T
from run44 import model, draw_cursor, parse_action, packet, V
from learn44 import Candidate
from precision44 import Precision
from index46 import lines
from collections import Counter
import json, cv2, hashlib


def compare():
    tags = ["replay44-46-16", "replay44-46-t5"]
    m = model()
    v = Precision(m)
    actor = Candidate(m, tags)
    totals = Counter()
    seen = {}
    with (T / "comparison.jsonl").open("w") as f:
        for name in ["regular", "short"]:
            for r in lines(T / name / "receipts.jsonl"):
                if r["model"] != tags[0]:
                    continue
                V.guard()
                frame = T / name / r["frame"]
                key = hashlib.sha256(frame.read_bytes()).hexdigest(), tuple(r["start"])
                if key not in seen:
                    im = cv2.imread(str(frame))
                    marked = im.copy()
                    draw_cursor(marked, r["start"])
                    seen[key] = v.features(im, marked)
                result = actor.decode(*seen[key], r["prompt"])
                assert packet(parse_action(result[tags[0]])) == r["action"]["cmd"]
                same = result[tags[0]] == result[tags[1]]
                totals[name] += 1
                totals[name + "_same"] += int(same)
                print(json.dumps(dict(batch=name, frame=r["frame"], same=same)), file=f)
    print(totals)


if __name__ == "__main__":
    compare()
