"""Fresh read-only end-to-end pass. Keep state history and evaluation labels separate."""

from pathlib import Path
from collections import defaultdict, Counter
import json
import time
import cv2
import numpy as np
from records49 import read, T
from trials49 import cases
from strategy49 import semantic_options
from cooperate49 import CooperativePolicy
from policy49 import DragPolicy
from run44 import model, V
from score49 import save


def main():
    m = model()
    bridge = CooperativePolicy(
        DragPolicy(m.vision, T / "v6", 4, T / "layout.npz", adaptive=True)
    )
    rng = np.random.default_rng(5013)
    counts = defaultdict(Counter)
    truth = {
        Path(r["path"]).name: r["labels"]
        for r in read(T / "manifest.jsonl")
        if r["split"] == "test"
    }
    with (T / "joint.jsonl").open("x") as f:
        for kind, p, h in cases():
            V.guard()
            begin = time.monotonic()
            result = bridge.review(p, h)
            cmds = []
            im = cv2.imread(str(p))
            start = rng.integers([1, 1], [im.shape[1] - 1, im.shape[0] - 1]).tolist()
            claimed = None
            for _ in range(2):
                packet = bridge.step(im, start, result)["packet"]
                if not packet:
                    break
                cmds.append(packet)
                end = [start[0] + packet["dx"], start[1] + packet["dy"]]
                if any(packet["keys"]):
                    if all(k == ["LB"] for k in packet["keys"]):
                        claimed = (start, end, "drag")
                    if packet["keys"] == [["LB"]] + [[]] * 5:
                        claimed = (end, end, "click")
                    break
                start = end
            plan = result["plan"]
            if kind in ("inventory", "hud"):
                pair = result.get("pair")
                wanted = "drag" if kind == "inventory" else "click"
                named = (
                    bool(pair and pair == ("天赋", "天赋"))
                    if kind == "hud"
                    else bool(
                        pair
                        and any(
                            pair == tuple(row[:2])
                            for row in semantic_options(result["before"])[0][
                                "同名更高品质的可比较选项"
                            ]
                        )
                    )
                )
                ok = bool(
                    named
                    and claimed
                    and claimed[2] == wanted
                    and all(
                        any(
                            a == n and np.max(np.abs(np.array(pt) - [x, y])) < rad
                            for a, x, y, rad in truth[p.name]
                        )
                        for n, pt in zip(pair, claimed[:2])
                    )
                )
            else:
                named = (
                    plan["intent"]
                    == dict(risk="暂缓", inspected="保留", talents="查看说明")[kind]
                )
                ok = named and not cmds
                if kind == "talents":
                    ok = (
                        ok
                        and result["evidence"]["balance"]
                        == result["before"]["points"]
                        == plan["balance"]
                        and plan["cost"] == -1
                    )
            counts[kind].update(
                dict(n=1, semantic=int(named), matched=int(ok), packets=len(cmds))
            )
            print(
                json.dumps(
                    dict(
                        kind=kind,
                        plan=plan,
                        commands=cmds,
                        ok=ok,
                        seconds=time.monotonic() - begin,
                    ),
                    ensure_ascii=False,
                ),
                file=f,
                flush=True,
            )
    save(T / "results/joint.csv", [dict(kind=k, **c) for k, c in counts.items()])


if __name__ == "__main__":
    main()
