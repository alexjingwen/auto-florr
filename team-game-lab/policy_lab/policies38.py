"""对各候选采用统一的原生动作协议。模型只使用前缀向量、当前画面和目标。"""

import sys, time
import numpy as np
from env38 import D
from data38 import root, inputs, read, append, digest
from judge import decode
from recovery37 import is_idle
import pref38, retrieve38

TAGS = [
    "grpo",
    "sft",
    "dpo",
    "kernel",
    "grpo_reader",
    "kernel_reader",
    "visual",
    "hybrid",
    "cascade",
]


def classified(h, goal):
    return dict(
        sft=pref38.predict_sft(h, goal),
        dpo=pref38.predict(h, goal),
        kernel=retrieve38.predict(h, goal),
    )


def fast_agreement(raw):
    a = decode(raw["dpo"])
    b = decode(raw["kernel"])
    return bool(
        a
        and a == b
        and not is_idle(a)
        and not a["dx"]
        and not a["dy"]
        and not a.get("wheel")
    )


def choose(raw, v):
    # 读字只处理明确的单击任务。轻量读字无把握时再看独立转录。
    named = v["branch"] == "reader"
    glyph = decode(v.get("glyph", ""))
    direct = v["raw"]
    reader = v["glyph"] if named and glyph and not is_idle(glyph) else direct
    return dict(
        grpo_reader=reader if named else raw["grpo"],
        kernel_reader=reader if named else raw["kernel"],
        visual=direct,
        hybrid=reader if named else direct,
        cascade=reader if named else raw["kernel"] if fast_agreement(raw) else direct,
    )


def tables(which, partial=False, offset=0):
    d = root(which)
    items = list(inputs(which))
    base = read(d / "backbone.jsonl")
    v = read(d / "factor.jsonl")
    if not partial:
        assert len(items) == len(base) == len(v)
    for (uid, img, goal), b, m in zip(items[offset:], base[offset:], v[offset:]):
        assert b["id"] == uid == m["id"]
        a = d / "frames" / (uid + ".npy")
        assert digest(a) == b["digest"]
        raw = dict(grpo=b["grpo"], **classified(np.load(a, allow_pickle=False), goal))
        row = {**raw, **choose(raw, m)}
        yield dict(id=uid, raw=row)


def run(which, follow=False):
    d = root(which)
    path = d / "predictions.jsonl"
    started = time.monotonic()
    verified = 0
    total = len(list(inputs(which)))
    while True:
        if time.monotonic() - started > 1800:
            raise TimeoutError("prediction stream")
        known = read(path)
        n = verified
        for n, r in enumerate(
            tables(which, partial=follow, offset=verified), verified + 1
        ):
            if n <= len(known):
                assert r == known[n - 1]
            else:
                append(path, r)
        verified = n
        if not follow or n == total:
            break
        if (D / "STOP").exists():
            raise InterruptedError("STOP")
        time.sleep(2)
    assert n == total == len(read(path))
    print(which, n, flush=True)


if __name__ == "__main__":
    run(sys.argv[1], "--follow" in sys.argv)
