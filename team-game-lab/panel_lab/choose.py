"""只用验证集比较两次训练，分数相同优先采用亚像素偏移增强的版本。"""

from hashlib import sha256
import json
import numpy as np
from env30 import guard, here
from fit import measure, selection_score, validation
from word_actor import load


def select():
    guard(True)
    rows, tiles, _, _ = validation(4)
    boxes = np.stack(tiles)
    candidates = {}
    for model in ("jitter", "varied"):
        path = here / (model + ".safetensors")
        stats = measure(load(path, expanded=True), rows, boxes)
        candidates[model] = dict(
            score=selection_score(stats),
            validation=stats,
            sha256=sha256(path.read_bytes()).hexdigest(),
        )
    winner = max(candidates, key=lambda s: candidates[s]["score"])
    data = (here / (winner + ".safetensors")).read_bytes()
    if sha256(data).hexdigest() != candidates[winner]["sha256"]:
        raise RuntimeError("model changed")
    with (here / "glyph32.safetensors").open("xb") as f:
        f.write(data)
    print(json.dumps(dict(selected=winner, candidates=candidates), indent=2))


if __name__ == "__main__":
    select()
