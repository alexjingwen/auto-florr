"""用强等待成本检查搜索边界，保留无主动惩罚的诊断配置。"""

import itertools, os, json, hashlib
from paths34 import HERE, guard
import sweep35 as s


def edge():
    for i, cell in enumerate(
        itertools.product((0.0, 0.04), (0.0, 0.25), (60.0, 120.0, 240.0))
    ):
        yield "r35_y%02d" % i, cell
    yield "r35_y12", (0.0, 0.0, 30.0)


def main():
    os.umask(0o077)
    guard(True)
    s.mx.set_memory_limit(7 * 2**30)
    s.mx.set_cache_limit(200 * 2**20)
    rows = json.loads((HERE / "manifest.json").read_text())
    ids, shape, cache = s.base.prepare(rows)
    pool, batches, dev = s.setup(rows, cache)
    del cache
    s.mx.clear_cache()
    for tag, cost in edge():
        file = s.OUT / (tag + ".json")
        if file.exists():
            if (
                json.loads(file.read_text())["sha"]
                != hashlib.sha256(
                    (HERE / (tag + ".safetensors")).read_bytes()
                ).hexdigest()
            ):
                raise ValueError("changed weights")
            continue
        s.train(tag, cost, ids, shape, pool, batches, dev)


if __name__ == "__main__":
    main()
