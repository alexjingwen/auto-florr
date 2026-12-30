"""Fixed unseen prompts on held-out AutoPlay backgrounds. No browser actions."""

from dataset46 import cache, records, T
from run44 import model, parse_action
from learn44 import Candidate, gesture
from final44 import features_at
from collections import Counter
import os, json


def prompts():
    for k, d in zip(["Left", "Right", "Up", "Down"], "左右上下"):
        for p in (
            f"向{d}按一下方向键",
            f"点按{d}方向键切换路线",
            f"光标向{d}走一步，按方向键",
            f"请按一下 Arrow{k} 键",
            f"按向{d}键移动一步",
        ):
            yield p, gesture(k), "arrow"
    for k, p in [
        ("W", "按住 W 向前走"),
        ("LB", "长按左键挖掘"),
        ("Space", "按住空格跳跃"),
        ("S", "向后退"),
        ("W Space", "向前跳跃"),
    ]:
        yield p, gesture(k, True), "hold"
    for k, p in [
        ("Space", "按一次空格键"),
        ("LB", "单击鼠标左键"),
        ("D", "按D右移"),
        ("A", "按A左移"),
    ]:
        yield p, gesture(k), "tap"
    for p in ["再观察一下，保持不动", "先暂停输入", "等待画面更新"]:
        yield p, gesture(), "wait"


def test():
    old = {r["sha"] for r in records("run1")}
    seen = Counter()
    policy = Candidate(model(), os.environ["CANDIDATES"].split(","))
    results = {name: Counter() for name in policy.nets}
    with (T / "probes.jsonl").open("w") as f:
        for r in records("run2"):
            if seen[r["game"]] >= 4 or r["sha"] in old or not cache(r).exists():
                continue
            old.add(r["sha"])
            seen[r["game"]] += 1
            feat = features_at(cache(r))
            for p, target, g in prompts():
                for name, pred in policy.decode(*feat, p).items():
                    a = parse_action(pred)
                    ok = a["keys_33ms"] == target and not any(a["mouse"].values())
                    results[name][g] += ok
                    results[name][g + "_n"] += 1
                    print(
                        json.dumps(
                            dict(
                                id=r["id"],
                                model=name,
                                goal=p,
                                group=g,
                                ok=ok,
                                expected=target,
                                action=a,
                            ),
                            ensure_ascii=False,
                        ),
                        file=f,
                    )
    print(seen)
    print(json.dumps(results, indent=2))
    (T / "results/probe.json").write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    test()
