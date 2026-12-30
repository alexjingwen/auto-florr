"""Refit the chosen heads from scratch, compare every tensor and remove the copy."""

import os
import subprocess
import tempfile
import sys
import json
from pathlib import Path
import numpy as np
from mlx.core import load
from records49 import T
from score49 import save


def main():
    code = Path(__file__).parent.resolve()
    rows = []
    with tempfile.TemporaryDirectory(dir=T) as path:
        root = Path(path)
        for name in ["manifest.jsonl", "tiles", "paired"]:
            (root / name).symlink_to(T / name)
        for arm in ["v4", "v6"]:
            subprocess.run(
                [sys.executable, str(code / "fit49.py")],
                env=dict(os.environ, T=str(root), ARM=arm),
                check=True,
            )
            assert json.loads((root / arm / "model.json").read_text()) == json.loads(
                (T / arm / "model.json").read_text()
            )
            for f in sorted((T / arm).glob("*.safetensors")):
                a, b = load(str(f)), load(str(root / arm / f.name))
                assert a.keys() == b.keys()
                err = max(
                    float(np.max(np.abs(np.asarray(a[k]) - np.asarray(b[k]))))
                    for k in a
                )
                rows.append(
                    dict(arm=arm, head=f.stem, tensors=len(a), max_absolute_delta=err)
                )
    save(T / "results/refit.csv", rows)


if __name__ == "__main__":
    main()
