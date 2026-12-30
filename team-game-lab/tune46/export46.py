"""Export the exact fresh supervision with verified frame references, excluding old replays."""

import json, hashlib
from dataset46 import cache, records, T
from train46 import fresh, failed, replay, gesture
from extra46 import extra
from tap46 import contrasts
from collections import Counter
import numpy as np


def fingerprint(values):
    h = hashlib.sha256()
    for v in values:
        h.update(np.ascontiguousarray(v).tobytes())
    return h.hexdigest()


def export():
    by_hash = {}
    verified = {}
    src = {
        r["id"]: r["kind"]
        for r in map(json.loads, (T / "sources.jsonl").read_text().splitlines())
    }
    for r in records("run1"):
        if r["episode"][:2] not in ("00", "01"):
            continue
        with np.load(cache(r)) as f:
            fp = fingerprint([f[k] for k in ("off", "conf", "z")])
            by_hash.setdefault(fp, r)
            if r["id"] in src:
                a = r["action"]
                k = (
                    fp,
                    src[r["id"]],
                    json.dumps(a["keys_33ms"]),
                    a["mouse"]["dx"],
                    a["mouse"]["dy"],
                )
                assert k not in verified
                verified[k] = r
    rng = np.random.default_rng(463)
    old = [e for e in replay() if rng.random() < 0.20]
    old.extend((*e, [0, 0], gesture(), None, "no_target") for e in failed())
    hist = Counter()
    ids = set()
    with (T / "supervision.jsonl").open("w") as f:
        for group, data in [
            ("both", fresh()),
            ("broad_extra", extra(old)),
            ("tap_extra", contrasts(np.random.default_rng(4672))),
        ]:
            for o, c, z, p, xy, keys, reg, g in data:
                if g not in ("gain", "setup", "contrast", "tap_hold"):
                    continue
                fp = fingerprint((o, c, z))
                r = (
                    verified[(fp, g, json.dumps(keys), *xy)]
                    if g in ("gain", "setup")
                    else by_hash[fp]
                )
                ids.add(r["id"])
                hist[group, g] += 1
                print(
                    json.dumps(
                        dict(
                            id=r["id"],
                            frame="run1/frames/" + r["before"],
                            sha=r["sha"],
                            cursor=r["cursor"],
                            prompt=p,
                            kind=g,
                            group=group,
                            relative=xy,
                            keys=keys,
                        ),
                        ensure_ascii=False,
                    ),
                    file=f,
                )
    print(hist, len(ids))


if __name__ == "__main__":
    export()
