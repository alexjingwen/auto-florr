"""Audit the sample and split contracts without loading the model."""

from pathlib import Path
import json
from collections import Counter


def audit():
    here = Path(__file__).resolve().parent
    training = set(range(46)) | set(range(50, 78)) | set(range(82, 226))
    calibration = {46, 47, 78, 79}
    evaluation = {48, 49, 80, 81} | set(range(226, 234))
    assert len(training) == 218 and len(training | calibration | evaluation) == 234
    groups = [("train", training), ("calibration", calibration), ("test", evaluation)]
    seen = set()
    for name, ids in groups:
        counts = Counter()
        for i in sorted(ids):
            path = here / f"batch{i:02}.json"
            rows = json.loads(path.read_text())
            assert len(rows) == 32
            for boxes, (px, py) in rows:
                assert 0 <= px < 448 and 0 <= py < 256
                assert len(set(b[0] for b in boxes)) == len(boxes) > 0
                key = json.dumps([boxes, px, py])
                assert key not in seen
                seen.add(key)
                for label, x, y, w, h in boxes:
                    assert 0 <= x < x + w <= 448 and 0 <= y < y + h <= 256
                    counts[label] += 1
        print(
            name,
            len(ids) * 32,
            "buttons",
            sum(counts.values()),
            "labels",
            len(counts),
            "range",
            min(counts.values()),
            max(counts.values()),
        )


if __name__ == "__main__":
    audit()
