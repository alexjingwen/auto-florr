"""导出浏览器裁片，不混入合成数据或全屏点位。附带留出集复核。"""

import hashlib
import numpy as np
from env30 import guard, here
from fit import prepare, family, fingerprint, WORDS


def export():
    guard(True)
    train, (_, valid) = prepare(4, False, False)
    dest = here / "buttons32.npz"
    tiles, targets, known, offsets = map(np.asarray, train)
    np.savez_compressed(
        dest,
        tiles=tiles,
        targets=targets,
        known=known,
        offsets=offsets,
        words=np.array(WORDS),
    )
    with np.load(dest, allow_pickle=False) as z:
        for name, value in zip(
            ("tiles", "targets", "known", "offsets", "words"), (*train, WORDS)
        ):
            if not np.array_equal(z[name], np.asarray(value)):
                raise ValueError(name)
        if not (
            (z["targets"] <= z["known"]).all() and (z["targets"].sum(axis=1) <= 1).all()
        ):
            raise ValueError("bad labels")
        unique = {fingerprint(t) for t in tiles}
        families = {family(t) for t in tiles}
        shared = families.intersection(map(family, valid))
        if len(unique) != len(tiles) or shared:
            raise ValueError("overlap")
        print(
            "unique",
            len(unique),
            "families",
            len(families),
            "validation_intersection",
            len(shared),
        )
        print("sha256", hashlib.sha256(dest.read_bytes()).hexdigest())


if __name__ == "__main__":
    export()
