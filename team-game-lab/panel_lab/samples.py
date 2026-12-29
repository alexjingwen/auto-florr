"""Reconstruct training targets from recorded scores. Evaluation pages cannot enter the cache."""

import json, sys, hashlib, collections
import cv2, numpy as np
from env30 import guard, here
from labels import BUTTONS, absent
from word_actor import proposals

SPLITS = {
    "batch1": [["forge", 660, 32001], ["fleet", 660, 32002], ["raid", 660, 32003]],
    "batch2": [["fleet", 880, 32102], ["raid", 880, 32103], ["forge", 880, 32101]],
    "batch3": [["fleet", 1056, 32302], ["raid", 1056, 32303], ["forge", 1056, 32301]],
    "batch4": [["forge", 660, 32501], ["fleet", 660, 32502], ["raid", 660, 32503]],
    "challenge": [["cabinet", 330, 32601]],
    "calibration": [["cabinet", 330, 32401]],
    "validation": [["cabinet", 462, 32201]],
}


def records(name):
    expected = [(game, i, seed) for game, n, seed in SPLITS[name] for i in range(n)]
    path = here / name
    lines = (path / "scores.jsonl").read_text().splitlines()
    if len(lines) != len(expected):
        raise ValueError("incomplete " + name)
    for (game, i, seed), line in zip(expected, lines):
        r = json.loads(line)
        key = f"{game}-{seed}-{i}"
        if (
            r["key"] != key
            or r["game"] != game
            or r["i"] != i
            or r["before"]["round"] != str(i)
            or r["after"]["round"] != str(i)
            or r["before"]["status"] != "ready"
            or r["before"]["goal"] != r["goal"]
            or r["after"]["goal"] != r["goal"]
            or int(r["after"]["score"]) - int(r["before"]["score"]) != int(r["hit"])
            or r["goal"] not in BUTTONS
            or r["negative"] != absent(game, i)
        ):
            raise ValueError(key)
        if r["hit"]:
            if not (
                r["sent"]
                and r["after"]["status"] == "success"
                and r["after"]["method"] == "click"
                and int(r["after"]["score"]) - int(r["before"]["score"]) == 1
                and not r["negative"]
            ):
                raise ValueError("bad click receipt")
            points = {r["goal"]: (r["x"] + r["cmd"]["dx"], r["y"] + r["cmd"]["dy"])}
        elif r["negative"]:
            points = {}
        else:
            continue
        yield path / (key + ".png"), seed, r["goal"], points


def prepare(name):
    guard(True)
    rows = []
    tiles = []
    coords = []
    counts = collections.Counter()
    for f, seed, q, points in records(name):
        if len(rows) % 64 == 0:
            guard()
        buf = f.read_bytes()
        digest = hashlib.sha256(buf).hexdigest()
        im = cv2.imdecode(np.frombuffer(buf, np.uint8), 1)
        start = len(tiles)
        for t, p in proposals(im, whole=True):
            tiles.append(t)
            coords.append(p)
        rows.append([seed, f.stem, q, points, start, len(tiles), digest])
        counts[q if points else "absent"] += 1
    print(name, len(rows), "frames", len(tiles), "patches", counts)
    np.savez(
        name, tiles=np.stack(tiles), coords=np.asarray(coords), records=json.dumps(rows)
    )


if __name__ == "__main__":
    for name in sys.argv[1:]:
        if name.startswith("collect-"):
            import run

            tag = name.removeprefix("collect-")
            run.run(tag, SPLITS[tag])
        else:
            prepare(name)
