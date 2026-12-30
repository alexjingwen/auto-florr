"""Supplement joint demonstrations with the actual Qwen command on each supported input sequence."""

from joint47 import T, rows, record
from learn44 import gesture
from run44 import D
from fit47 import read
from collections import Counter
import json
from pathlib import Path


def main():
    data = read()
    known = {r["sha"] for r in data}
    used = set()
    dev = []
    for r in rows("commands"):
        i = r["i"]
        choice = record(
            f"commands/{i}",
            r["game"],
            Path(r["frame"]),
            T / "commands" / f"{i}.npz",
            r,
            "instruction",
            "fit",
            "command_replay",
            r["requested"],
            r["target"],
        )
        choice["supervision"] = "archived_label"
        if r["requested"] in used or r["sha"] in known:
            dev.append(choice)
            continue
        used.add(r["requested"])
        data.append(choice)
    # An acknowledged backstep from a later pilot, not part of the 254-row experiment.
    r = rows("mc8")[3]
    assert r["action"]["keys_33ms"] == gesture("S", True) and r["receipt"]["applied"]
    data.append(
        record("mc8/3", "mc", T / "mc8/3.png", T / "mc8/3.npz", r, "backstep", "fit")
    )
    vocab = json.loads((D / "extended.json").read_text())
    counts = Counter(vocab.index(json.dumps(r["target"]["keys_33ms"])) for r in data)
    print(len(data), len(used), len(dev), len(counts), counts)
    assert set(counts) == set(range(len(vocab)))
    for name, log in [("full_fit", data), ("command_check", dev)]:
        with (T / f"{name}.jsonl").open("w") as f:
            for row in log:
                print(json.dumps(row, ensure_ascii=False), file=f)
    coverage = [dict(keys=json.loads(v), n=counts[i]) for i, v in enumerate(vocab)]
    (T / "results/coverage.json").write_text(
        json.dumps(coverage, ensure_ascii=False, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
