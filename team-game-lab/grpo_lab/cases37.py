"""只改随机种子及任务措辞，132 张图像与旧任务帧分开。"""

import json
import random
from env37 import D, SOURCE
import lab36
from fresh35 import cases


def tasks():
    records = cases("test")
    rng = random.Random(370601)
    rng.shuffle(records)
    for r, seed in zip(records, rng.sample(range(4000000, 4999999), len(records))):
        r["seed"] = seed
        if r["scene"].startswith("menu"):
            r["goal"] = f"单击整词为「{r['icon']}」的唯一按钮。缺少精确匹配时保持静止。"
    assert len(records) == 132
    return records


def setup():
    lab36.DATA = D
    lab36.FRAMES = D / "frames"
    lab36.SWAP = False
    lab36.tasks = tasks


def inputs():
    setup()
    yield from lab36.inputs()


if __name__ == "__main__":
    setup()
    lab36.capture()
    block = set()
    for path in (
        SOURCE / "research36/run/inputs.json",
        SOURCE / "research36/run/swap/inputs.json",
    ):
        block.update(r["digest"] for r in json.loads(path.read_text()))
    assert not block.intersection(
        {r["digest"] for r in json.loads((D / "inputs.json").read_text())}
    )
