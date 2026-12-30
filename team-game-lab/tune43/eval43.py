"""Full-vocabulary greedy rollouts, shared frozen context. Never use targets to decode."""

import sys, os, json, time
from pathlib import Path
from collections import Counter
import mlx.core as mx

HERE = Path(__file__).resolve().parent
LAB = Path(os.environ.get("REWARD_LAB", HERE.parent / "reward_lab")).resolve()
sys.path.insert(0, str(LAB))
from regions import region_for
from reward import reward, outcome

CWD = Path.cwd()
from predict34 import Decoder

TAGS = ["ce43", "joint43", "wait43", "act43"]


def decoder(run, tags):
    d = Decoder(["base"])
    d.adapters = {
        name: None if name == "base" else mx.load(str(run / (name + ".safetensors")))
        for name in tags
    }
    return d


def summarize(rows, records):
    counts = {}
    for i, rec in enumerate(records):
        assert rec["id"] == rows[i]["id"]
        r = rows[i]
        for tag, raw in rec["pred"].items():
            val = reward(r["action"], raw, region=region_for(r))
            typ = outcome(val, raw)
            if not r["active"]:
                typ = "wait" if val == 1 else "bad_wait" if val == -2 else "misfire"
            c = counts.setdefault(tag, Counter())
            c[typ] += 1
            c["reward"] += val
    return counts


if __name__ == "__main__":
    os.umask(0o077)
    run = CWD
    rows = [
        r
        for r in json.loads((LAB / "manifest.json").read_text())
        if r["split"] == "valid"
    ]
    d = decoder(run, ["base", *TAGS])
    f = run / "decoded.jsonl"
    records = list(map(json.loads, f.read_text().splitlines())) if f.is_file() else []
    with f.open("a") as out:
        for i, r in enumerate(rows):
            if i < len(records):
                continue
            t = time.monotonic()
            pred = d.run(r["frame"], r["goal"])
            entry = dict(id=r["id"], pred=pred, sec=time.monotonic() - t)
            records.append(entry)
            print(json.dumps(entry), file=out, flush=True)
            if i % 10 == 9:
                print(i + 1, round(mx.get_peak_memory() / 2**30, 3), flush=True)
    stats = summarize(rows, records)
    print(stats)
    (run / "scores.json").write_text(json.dumps(stats))
