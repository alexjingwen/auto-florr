import json, os, fcntl
from paths34 import ROOT, HERE, guard, feature
import engine
from fast import Prefix
import mlx.core as mx


def extract():
    os.chdir(HERE)
    rows = [
        r
        for r in json.loads((HERE / "manifest.json").read_text())
        if not feature(r).exists()
    ]
    if not rows:
        return
    mx.set_cache_limit(200 * 2**20)
    mx.set_memory_limit(13 * 2**30)
    with (ROOT / "worker-locks/compact-load").open("a") as gate:
        fcntl.flock(gate, fcntl.LOCK_EX)
        guard(True)
        m, p = engine.base()
        prefix = Prefix(m, p)
    for i, r in enumerate(rows):
        if i % 4 == 0:
            guard()
        h, y = prefix.run(r)
        if i == 0:
            a, b = engine.features(m, p, r)
            a, bf = a.astype(mx.float32), h.astype(mx.float32)
            cos = (
                ((a * bf).sum(-1) / mx.sqrt((a * a).sum(-1) * (bf * bf).sum(-1)))
                .mean()
                .item()
            )
            print("prefix alignment", cos)
            assert cos > 0.995 and y.tolist() == b.tolist()
        tmp = feature(r).with_suffix(".part.safetensors")
        mx.save_safetensors(str(tmp), dict(h=h, y=y))
        tmp.replace(feature(r))
        if i % 16 == 0 or i + 1 == len(rows):
            print(
                "features",
                i + 1,
                len(rows),
                "peak_GiB",
                round(mx.get_peak_memory() / 2**30, 2),
            )


if __name__ == "__main__":
    os.umask(0o077)
    extract()
