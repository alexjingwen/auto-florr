"""Interpolate A16 with balanced SFT. No new optimizer steps or visual training."""

import os
from pathlib import Path

import mlx.core as mx


def merge(a, b, fraction):
    if not (0 <= fraction <= 1) or set(a) != set(b):
        raise ValueError("incompatible weights")
    if any(a[k].shape != b[k].shape for k in a):
        raise ValueError("incompatible shape")
    return {k: (1 - fraction) * a[k] + fraction * b[k] for k in a}


if __name__ == "__main__":
    d, t = (Path(os.environ[k]) for k in ["D", "T"])
    base = mx.load(str(d / "replay44-46-16.safetensors"))
    new = mx.load(str(t / "replay44-48-b64.safetensors"))
    for i in [20, 40, 60, 80]:
        name = f"replay44-48-m{i}.safetensors"
        mx.save_safetensors(str(t / name), merge(base, new, i / 100))
        if not (d / name).exists():
            (d / name).symlink_to(t / name)
        assert (d / name).samefile(t / name)
