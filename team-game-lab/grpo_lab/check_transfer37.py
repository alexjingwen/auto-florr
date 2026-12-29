"""对历史任务已保存的候选做配对复核，不读取场景标签来决定重试。"""

from pathlib import Path
import json
from collections import Counter
from env37 import ARTIFACTS, HERE, D
from infer37 import sha, TEMPS
from recovery37 import recover, is_idle
from judge import compare, decode


def alternatives(candidates, rep, repeats, visual):
    cold = candidates[0]
    hot = candidates[1 + rep : 1 + 4 * repeats : repeats]
    assert len(hot) == 4

    def choose(opts, agree=False):
        # 单张旧图只模拟满足重试门槛时的候选选择，不能判断现场是否已卡住。
        return recover(
            cold,
            cold,
            opts,
            same_task=True,
            unchanged=True,
            sent=False,
            waiting=False,
            urgent=False,
            agree=agree,
        )

    vote = choose(hot, True)
    visual_only = choose([visual]) if visual is not None else cold
    return dict(
        cold=cold,
        heat=choose(hot),
        vote=vote,
        menu=visual_only,
        menu_vote=visual_only if visual is not None else vote,
        **{str(t): candidates[1 + rep + i * repeats] for i, t in enumerate(TEMPS[1:])},
    )


def measure(rows, predicted, visual, model, rep, repeats):
    total = {}
    paired = {}
    for r, p in zip(rows, predicted, strict=True):
        assert r["id"] == p["id"]
        options = alternatives(p[model], rep, repeats, visual.get(p["id"]))
        status = {k: compare(decode(v), r["reference"]) for k, v in options.items()}
        for name, value in status.items():
            total.setdefault(name, Counter())[value] += 1
            if status["cold"] == "idle":
                paired.setdefault(name, Counter())[value] += 1
    return dict(overall=total, from_idle=paired)


def click_kind(raw):
    cmd = decode(raw)
    if cmd is None:
        return "invalid"
    if is_idle(cmd):
        return "idle"
    if not any(cmd["keys"]) and not cmd.get("wheel"):
        return "move_only"
    if any("LB" in part for part in cmd["keys"]):
        return "left_button"
    return "other_input"


def diagnose(rows, batch, visual):
    # 仅诊断含引号的点击任务，独立读字不接收主策略动作或答案。
    result = {name: Counter() for name in ("cold_kind", "cold", "menu", "reader")}
    for r, p in zip(rows, batch, strict=True):
        assert r["id"] == p["id"]
        if p["id"] not in visual:
            continue
        cold = p["rl"][0]
        direct = visual[p["id"]]
        result["cold_kind"][click_kind(cold)] += 1
        for tag, raw in (
            ("cold", cold),
            ("menu", direct if is_idle(decode(cold)) else cold),
            ("reader", direct),
        ):
            result[tag][compare(decode(raw), r["reference"])] += 1
    return result


def run():
    from menu37 import predictions

    rows = json.loads((ARTIFACTS / "round35/cross.json").read_text())
    assert len(rows) == len(set(r["digest"] for r in rows)) == 32
    assert all(sha(Path(r["frame"])) == r["digest"] for r in rows)
    visual = predictions((r["id"], Path(r["frame"]), r["goal"]) for r in rows)
    print("quoted", len(visual))
    report = {
        "quoted": len(visual),
        "ref_retries": {},
        "rl_retries": {},
        "peak_gib": {},
        "quoted_clicks": {},
    }
    for mode, repeats in [("cross", 3), ("full", 1)]:
        path = D / (mode + ".jsonl")
        batch = [json.loads(line) for line in path.read_text().splitlines()]
        assert len(batch) == 32
        report["peak_gib"][mode] = max(o["peak"] for o in batch)
        report["quoted_clicks"][mode] = diagnose(rows, batch, visual)
        for model in ("ref", "rl"):
            measures = [
                measure(rows, batch, visual, model, rep, repeats)
                for rep in range(repeats)
            ]
            report[model + "_retries"][mode] = measures
            for m in measures:
                print(
                    mode,
                    model,
                    [
                        (k, c["match"], c["idle"], c["invalid"])
                        for k, c in m["overall"].items()
                    ],
                )
    (HERE / "retries37.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    run()
