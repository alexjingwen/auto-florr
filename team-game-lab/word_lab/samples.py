"""Build training and validation sets from confirmed browser actions only."""

import json, hashlib, collections, sys
import cv2, numpy as np
from env30 import here, guard
from word_actor import proposals

old = here.parent / "link30"
if not old.exists():
    old = here.parent / "similar_targets"
TRAIN = {
    3301,
    3302,
    3303,
    4011,
    4012,
    4013,
    9101,
    9102,
    9103,
    9501,
    9502,
    9503,
    9801,
    9802,
    9803,
}
VALID = {
    3501,
    3502,
    3503,
    4401,
    4402,
    4403,
    9301,
    9302,
    9303,
    9601,
    9602,
    9603,
    9901,
    9902,
    9903,
}


def observations(folder):
    for line in (folder / "scores.jsonl").read_text().splitlines():
        r = json.loads(line)
        seed = int(r["key"].split("-")[1])
        if seed not in TRAIN | VALID:
            raise ValueError(r["key"])
        if not (r["hit"] or r["negative"]):
            continue
        label = r["goal"]
        points = {}
        if r["hit"]:
            cmd = r["cmd"]
            x, y = r["x"] + cmd["dx"], r["y"] + cmd["dy"]
            if cmd["drag"]:
                points["飞船"] = (x, y)
                x += cmd["drag"][0]
                y += cmd["drag"][1]
            points[label] = (x, y)
        yield folder / (r["key"] + ".png"), seed, label, points


def prepare(folder, save, stress=False):
    tiles = []
    coords = []
    records = []
    totals = collections.Counter()
    guard(True)
    for f, seed, q, points in observations(folder):
        if len(records) % 64 == 0:
            guard()
        im = cv2.imread(str(f))
        if stress:
            # Exercise compression and downsampling without crossing split boundaries.
            # Derivatives inherit the source group, never count as new observations.
            scale = (
                0.78
                if seed in VALID
                else (0.72, 0.83, 0.91)[int(f.stem.split("-")[-1]) % 3]
            )
            im = cv2.resize(im, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            points = {
                name: (round(u * scale), round(v * scale))
                for name, (u, v) in points.items()
            }
            encoded = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 76])[1]
            im = cv2.imdecode(encoded, 1)
            digest = hashlib.sha256(encoded).hexdigest()
        else:
            digest = hashlib.sha256(f.read_bytes()).hexdigest()
        start = len(tiles)
        for t, p in proposals(im):
            tiles.append(t)
            coords.append(p)
        records.append([seed, f.stem, q, points, start, len(tiles), digest])
        found = all(
            any(abs(x - u) < 8 and abs(y - v) < 8 for u, v, h in coords[start:])
            for x, y in points.values()
        )
        totals[
            seed, "negative" if not points else ("positive" if found else "miss")
        ] += 1
    print(folder, len(tiles), totals)
    np.savez(
        save,
        tiles=np.stack(tiles),
        coords=np.asarray(coords),
        records=json.dumps(records),
    )


def dataset(names):
    seen = set()
    for name in names:
        with np.load(name + ".npz", allow_pickle=False) as data:
            t = data["tiles"]
            p = data["coords"]
            for seed, k, q, points, i, j, digest in json.loads(str(data["records"])):
                if digest in seen:
                    raise ValueError("duplicate " + k)
                seen.add(digest)
                yield seed, k, q, points, t[i:j], p[i:j]


if __name__ == "__main__":
    for name in sys.argv[1:]:
        prepare(
            old / name[3:]
            if name.startswith("old")
            else here / name.removeprefix("zoom"),
            name,
            name.startswith("zoom"),
        )
