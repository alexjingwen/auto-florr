"""双布局反向交叉，并加入同名按钮不唯一题。"""

import json
from collections import Counter

from lab36 import DATA, NOVEL, SWAP, capture

# 下列项目模块依赖 lab36 初始化的路径。
from judge import decode, score

from decisions36 import read, replay
from query36 import run


def audit():
    assert SWAP
    batches = [
        json.loads(s) for s in (DATA / "tiles-events.jsonl").read_text().splitlines()
    ]
    source = json.loads((DATA / "cases.json").read_text())
    actions = read("tiles")
    assert len(batches) == len(source) == len(actions) == 108
    by = {}
    for batch, s in zip(batches, source):
        (r,) = batch
        assert r["tag"] == "region" and all(r[k] == v for k, v in s.items())
        assert r["cmd"] == decode(actions[r["id"]]["raw"])
        kind = (
            ("novel" if s["scenario"]["icon"] in NOVEL else "known")
            + "_"
            + s["scenario"]["scene"]
        )
        by.setdefault(kind, Counter())[score(r, "native")] += 1
    assert len(by) == 6 and all(sum(v.values()) == 18 for v in by.values())
    (DATA / "score.json").write_text(json.dumps(by, indent=2))
    print(by)


if __name__ == "__main__":
    if not SWAP:
        raise ValueError("use TEST36_SWAP=1")
    capture()
    run("region")
    replay("tiles")
    audit()
