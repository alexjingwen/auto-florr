"""Refit in a temporary directory, compare every saved tensor, discard the duplicates."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import fit47
import mlx.core as mx

import fit48


def check():
    real = fit48.T
    result = []
    with TemporaryDirectory(dir=real) as tmp:
        fit47.T = fit48.T = Path(tmp)
        fit48.D = Path(tmp) / "links"
        fit48.D.mkdir()
        fit48.main()
        for path in sorted(Path(tmp).glob("*.safetensors")):
            a = mx.load(str(path))
            b = mx.load(str(real / path.name))
            assert set(a) == set(b)
            change = max(mx.abs(a[k] - b[k]).max().item() for k in a)
            result.append({"model": path.stem, "max_abs": change})
    assert len(result) == 16
    (real / "results/refit.json").write_text(json.dumps(result, indent=2) + "\n")
    print(len(result), max(r["max_abs"] for r in result))


if __name__ == "__main__":
    check()
