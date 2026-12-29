"""只跑冻结的原版与第 35 轮实测后选出的对照。"""

import hashlib
import json
import os
import time

from lab36 import ARTIFACTS, DATA, guard, inputs


def run():
    import predict34
    from predict34 import Decoder, mx

    predict34.HERE = ARTIFACTS
    tags = ["base", "r35_x05"]
    expected = json.loads((ARTIFACTS / "round35/selection.json").read_text())["hashes"][
        tags[1]
    ]
    if (
        hashlib.sha256(
            (ARTIFACTS / (tags[1] + ".safetensors")).read_bytes()
        ).hexdigest()
        != expected
    ):
        raise ValueError("adapter changed")
    f = DATA / "native.jsonl"
    done = (
        {r["id"] for r in map(json.loads, f.read_text().splitlines())}
        if f.exists()
        else set()
    )
    jobs = [j for j in inputs() if j[0] not in done]
    if not jobs:
        return
    dec = Decoder(tags)
    for i, (uid, png, goal) in enumerate(jobs, 1):
        guard()
        start = time.monotonic()
        result = dec.run(png, goal)
        assert set(result) == set(tags)
        with f.open("a") as out:
            print(
                json.dumps(dict(id=uid, raw=result, seconds=time.monotonic() - start)),
                file=out,
            )
        if i % 8 == 0 or i == len(jobs):
            print(i, len(jobs), round(mx.get_peak_memory() / 2**30, 3), flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    run()
