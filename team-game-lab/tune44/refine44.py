from learn44 import D
import numpy as np
import json
from learn44 import gesture
import learn44 as old

original = old.examples


def extra_examples(camera=old.camera_examples):
    rng = np.random.default_rng(625)
    for file in sorted((D / "menus").glob("*.npz")):
        with np.load(file) as a:
            pt, word, box = json.loads(str(a["meta"]))
            f = a["off"], a["conf"], a["z"]
        region = dict(origin=pt, box=box, others=[])
        for name in ("开始", "继续", "确定"):
            found = name == word
            for goal in (f"请点击「{name}」", name, f"找到{name}，不存在就等待"):
                yield (
                    *f,
                    goal,
                    [0, 0],
                    gesture("LB" if found else ""),
                    region if found else None,
                    "feedback",
                )
    views = []
    for file in sorted(D.glob("mc[1-5]/*.npz")):
        with np.load(file) as a:
            views.append((a["off"], a["conf"], a["z"]))
    for v in views:
        for name in ("开始", "确定", "继续"):
            yield (
                *v,
                f"找到「{name}」并单击，找不到就保持静止。",
                [0, 0],
                gesture(),
                None,
                "missing",
            )
    for e in original(camera):
        yield e
        if e[-1] == "mine" and any(e[5]):
            for p in [
                "扫雷：选择还没打开的安全格，点一下。",
                "选择一个未揭开的格子",
                "请点击未翻开的格子",
                "点开一个安全方格",
            ]:
                yield *e[:3], p, *e[4:]
        if e[-1] in ("arcade", "instruction", "target") and rng.random() < 0.3:
            views.append(e[:3])
    for k, phrases in [
        ("Space", "长按空格|按住空格|持续跳跃|长按空格键上浮|按住空格跳跃|向上游"),
        (
            "W Space",
            "向前跳跃|向前游泳|按住W和空格|长按W+空格|前进并跳跃|向前跳|往前跳上岸|跳起前进|同时按住空格和W|前进跳跃",
        ),
        ("S", "向后退|退后|长按S后退|按住S|向后移动|往后走"),
        ("W", "向前移动|长按W|继续前进|往前走|长按W键靠近"),
        ("LB", "长按左键挖掘|按住左键采集|持续按住鼠标左键|长按左键破坏|按住左键挖"),
    ]:
        for p in phrases.split("|"):
            for _ in range(14):
                yield (
                    *views[rng.integers(len(views))],
                    p,
                    [0, 0],
                    gesture(k, True),
                    None,
                    "hold",
                )


if __name__ == "__main__":
    old.train("refine", extra_examples)
