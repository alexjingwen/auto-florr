from pathlib import Path
from records49 import read, T, root
import hashlib
import cv2
import numpy as np
import mlx.core as mx
from vision49 import encode
from run44 import model, V


def main():
    V.guard(True)
    vision = model().vision
    out = T / "cache"
    out.mkdir(exist_ok=True)
    for i, r in enumerate(read(T / "manifest.jsonl")):
        p = out / (r["sha"] + ".npy")
        if p.exists():
            continue
        if i % 20 == 0:
            print(i, mx.get_peak_memory() / 2**30, flush=True)
            V.guard()
        f = r["path"]
        c = (
            root
            / "link29/cache"
            / (
                hashlib.sha256(
                    str(Path(f).relative_to(root / "link29")).encode()
                ).hexdigest()
                + ".safetensors"
            )
            if r["game"] not in ("inventory", "hud")
            else None
        )
        z = mx.load(str(c))["z"] if c and c.exists() else None
        im = cv2.imread(f)
        np.save(p, encode(vision, im, z))


if __name__ == "__main__":
    main()
