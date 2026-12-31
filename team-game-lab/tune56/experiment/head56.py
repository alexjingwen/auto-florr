"""Export only the local model's output projection, memory mapped and local-only."""

import os, sys
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path.home() / "llama.cpp/gguf-py"))
import gguf


def main():
    for file in sorted(Path.home().glob("models/qwen4*/Qwen4*gguf")):
        for t in gguf.GGUFReader(file).tensors:
            if t.name != "output.weight":
                continue
            n, d = map(int, t.shape[::-1])
            out = np.lib.format.open_memmap(
                "base.tmp", mode="w+", dtype="float32", shape=(n, d)
            )
            for off in range(0, n, 512):
                out[off : off + 512] = gguf.dequantize(
                    t.data[off : off + 512], t.tensor_type
                )
            assert np.isfinite(out[[0, 32, n - 1]]).all()
            out.flush()
            print(n, d, float(out[32].std()), flush=True)
            os.replace("base.tmp", "base.npy")
            return
    raise RuntimeError("missing Qwen LM head")


if __name__ == "__main__":
    main()
