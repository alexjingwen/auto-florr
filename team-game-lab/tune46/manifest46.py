"""Portable integrity check for private raw events, screenshots, supervision and policy weights."""

from index46 import T, lines, sha
from collections import Counter
import os, sys

os.umask(0o077)


def validate(runs):
    entries = {}
    images = set()
    for name in runs:
        for r in lines(T / name / "events.jsonl"):
            k = f"{name}/{r['episode']}/{r['step']}"
            assert k not in entries
            entries[k] = r
            images.add(r["sha"])
    for s in lines(T / "supervision.jsonl"):
        r = entries[s["id"]]
        assert (
            s["id"].startswith(("run1/00-", "run1/01-"))
            and s["sha"] == r["sha"]
            and s["cursor"] == r["cursor"]
        )
        assert sha(T / s["frame"]) == s["sha"]
        if s["kind"] in ("gain", "setup"):
            assert s["keys"] == r["action"]["keys_33ms"]
            assert s["relative"] == [r["action"]["mouse"][k] for k in ["dx", "dy"]]
    for r in lines(T / "next_gains.jsonl"):
        assert (
            r["split"] == "future"
            and r["label"] == "gain"
            and not r["duplicate"]
            and r["sent"]
            and r["game"] != "runner"
            and r["delta"] > 0
        )
    assert set(entries) == {r["id"] for r in lines(T / "index.jsonl")}
    for n in ("regular", "short"):
        ref = {
            r["i"]: r
            for r in lines(T / n / "events.jsonl")
            if r["model"] == "replay44-46-16"
        }
        test = lines(T / ("tap_" + n) / "events.jsonl")
        assert len(ref) == len(test) == 48
        for r in test:
            assert ref[r["i"]]["before"] == r["before"]
        print(
            n,
            "equal initial images",
            sum(ref[r["i"]]["digest"] == r["digest"] for r in test),
        )
    print(
        "events",
        len(entries),
        "unique",
        len(images),
        "episodes",
        len({i.rsplit("/", 1)[0] for i in entries}),
    )
    grouped = Counter()
    paths = sorted(
        p
        for p in T.rglob("*")
        if p.is_file()
        and p.suffix
        in (".png", ".py", ".sh", ".json", ".jsonl", ".safetensors", ".csv", ".log")
        and "__pycache__" not in p.parts
    )
    with (T / "checksums.sha256").open("w") as f:
        for path in paths:
            print(sha(path), str(path.relative_to(T)), sep="  ", file=f)
            grouped[path.suffix] += 1
    print(grouped)


if __name__ == "__main__":
    validate(sys.argv[1:])
