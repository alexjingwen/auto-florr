from pathlib import Path
import numpy as np, json


def store(path, d, draws, rewards, game, split, meta):
    nodes = list(d.cache)
    paths = [{str(nodes.index(p)): j for p, j in steps} for _, steps in draws]
    info = dict(
        game=game,
        split=split,
        meta=meta,
        paths=paths,
        labels=[s for s, _ in draws],
        reward=rewards,
        temp=d.temp,
        nodes=len(nodes),
    )
    pack = {
        f"{i}{key}": arr
        for i, t in enumerate(d.cache.values())
        for key, arr in zip("hip", t)
    }
    out = Path(path)
    out.parent.mkdir(exist_ok=True)
    with open(out.with_suffix(".tmp"), "wb") as f:
        np.savez(f, info=json.dumps(info, ensure_ascii=False), **pack)
    out.with_suffix(".tmp").replace(out)
