"""独立背景的后验复核。"""

import json
from collections import Counter

import quality36 as q
import train_cursor36 as t
from lab36 import DATA


def evaluate():
    t.init()
    rows = list(q.cases(t, True))
    assert len(rows) == 504
    stats = Counter()
    for kind, d, z in rows:
        accepted = q.accept(z)
        if kind in ("blank", "duplicate"):
            stats[kind + "_accepted" if accepted else kind + "_rejected"] += 1
        else:
            stats["skip" if not accepted else "localized" if d <= 8 else "wrong"] += 1
    print(stats)
    (DATA / "holdout.json").write_text(json.dumps(stats))


if __name__ == "__main__":
    evaluate()
