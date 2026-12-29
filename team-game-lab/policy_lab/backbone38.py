"""同一次前向取得 GRPO 贪心动作及两个无动作泄漏的前缀向量。"""

import sys, time, json
import numpy as np
from env38 import SOURCE
from data38 import root, digest, pending, append
from native37 import Actor, mx


def run(splits):
    model = None
    for which in splits:
        folder = root(which)
        path = folder / "backbone.jsonl"
        for i, uid, img, goal in pending(which, path):
            if model is None:
                weight = SOURCE / "grpo37/run/grpo32.safetensors"
                assert (
                    digest(weight)
                    == "6d12d0dd6d40541c5d566f8bbe830317d8aba4ee5e21143c3a64569867b84678"
                )
                model = Actor()
                delta, metadata = mx.load(str(weight), return_metadata=True)
                assert json.loads(metadata["vocab"]) == model.vocab
            start = time.monotonic()
            raw, _, features = model.decode_group(img, goal, [0.0], 38000 + i, delta)
            h = np.asarray(features)
            assert h.shape == (2, 4096) and np.isfinite(h).all()
            dst = folder / "frames" / (uid + ".npy")
            np.save(dst, h, allow_pickle=False)
            row = dict(
                id=uid,
                grpo=raw[0],
                digest=digest(dst),
                seconds=time.monotonic() - start,
                peak=mx.get_peak_memory() / 2**30,
            )
            append(path, row)
            print(
                which,
                i + 1,
                round(row["seconds"], 2),
                round(row["peak"], 3),
                flush=True,
            )


if __name__ == "__main__":
    run(sys.argv[1:])
