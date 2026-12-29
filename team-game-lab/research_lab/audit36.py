"""从实际游戏回执重算汇总。失败、漏点、缺失时误点分别计数。"""

import hashlib
import json
from collections import Counter
from statistics import mean, median

from lab36 import DATA, HERE, NOVEL, inputs, tasks

# 下列项目模块依赖 lab36 初始化的路径。
from judge import decode, score

import multi36
from decisions36 import TAGS, read


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def lines(path):
    return [json.loads(l) for l in path.read_text().splitlines()]


def trials():
    cases = json.loads((DATA / "cases.json").read_text())
    assert [r["scenario"] for r in cases] == tasks()
    assert len({r["digest"] for r in cases}) == len(cases) == 168
    assert [(i, goal) for i, _, goal in inputs()] == [
        (r["id"], r["scenario"]["goal"]) for r in cases
    ]
    stats = {}
    total = 0
    for group, tags in TAGS.items():
        source = lines(DATA / (group + ".jsonl"))
        receipts = lines(DATA / (group + "-events.jsonl"))
        active = cases if group == "core" else cases[:72]
        assert len(receipts) == len(active)
        assert len(source) == len(receipts) * len(tags)
        for i, (batch, case) in enumerate(zip(receipts, active)):
            s = case["scenario"]
            scene = s["scene"]
            kind = (
                ("novel" if s["icon"] in NOVEL else "known")
                if scene.startswith("menu")
                else "native"
            )
            kind += (
                "_act"
                if s["expected"] or scene in ("camera", "aim", "scroll")
                else "_wait"
            )
            assert [r["tag"] for r in batch] == tags
            for j, r in enumerate(batch):
                cmd = source[i * len(tags) + j]
                assert all(r[k] == v for k, v in case.items())
                assert (cmd["tag"], cmd["id"]) == (r["tag"], r["id"])
                assert decode(cmd["raw"]) == r["cmd"]
                stats.setdefault(r["tag"], {}).setdefault(kind, Counter())[
                    score(r, "native")
                ] += 1
                total += 1
    assert total == 912
    times = {}
    for tag in ("whole", "region", "small"):
        data = read(tag)
        assert set(data) == {s["id"] for s in cases[:72]}
        values = [r["seconds"] for r in data.values()]
        times[tag] = dict(mean=round(mean(values), 4), median=round(median(values), 4))
    a, b = read("region"), read("small")
    assert all(r["boxes"] == b[k]["boxes"] for k, r in a.items())
    return dict(count=total, metrics=stats, model_seconds=times)


def panel(version):
    dest = multi36.DEST / version
    records = lines(dest / "scores.jsonl")
    report = multi36.summary(version)
    reasons = Counter()
    late = Counter()
    latency = []
    for r in records:
        reason = r["cmd"]["diagnostics"]["reason"]
        if r["sent"] and not r["hit"]:
            late["sent_wrong"] += 1
        if not r["sent"] and r["cmd"]["act"]:
            late["blocked"] += 1
        if r["sent"] and not r["cmd"]["act"]:
            raise ValueError("unsolicited")
        assert r["goal"] == r["before"]["goal"] and r["before"]["round"] == r["after"][
            "round"
        ] == str(r["i"])
        assert r["hit"] == bool(
            r["sent"]
            and r["after"]["status"] == "success"
            and r["after"]["method"] == ("drag" if r["game"] == "dock" else "click")
            and int(r["after"]["score"]) - int(r["before"]["score"]) == 1
        )
        if r["negative"]:
            assert not r["hit"]
        reasons[reason] += 1
        if reason in ("invalid_transcript", "no_boxes", "pointer_rejected"):
            late["rejected_absent" if r["negative"] else "rejected_present"] += 1
        if reason == "transcribed":
            late["verified_hit" if r["hit"] else "bad"] += 1
        if r["negative"] and r["cmd"]["act"]:
            late["false_positive"] += 1
        latency.append(r["ms"])
    return dict(
        scores=report,
        reasons=reasons,
        diagnostics=late,
        mean_ms=round(mean(latency), 2),
        median_ms=round(median(latency), 2),
    )


def compare_panel(a, b):
    # 起点会随前面的真实操作而变，原始关卡不应因候选模型改变。
    first = multi36.DEST / a
    second = multi36.DEST / b
    pairs = list(
        zip(lines(first / "scores.jsonl"), lines(second / "scores.jsonl"), strict=True)
    )
    for x, y in pairs:
        assert all(x[k] == y[k] for k in ("key", "game", "i", "goal", "negative"))
    return dict(
        same_png=sum(
            digest(first / (x["key"] + ".png")) == digest(second / (x["key"] + ".png"))
            for x, y in pairs
        ),
        same_start=sum((x["x"], x["y"]) == (y["x"], y["y"]) for x, y in pairs),
        missed_to_hit=sum(not x["hit"] and y["hit"] for x, y in pairs),
        hit_to_missed=sum(x["hit"] and not y["hit"] for x, y in pairs),
    )


def run():
    report = trials()
    report["panels"] = {
        v: panel(v)
        for v in ("before", "after", "isolated", "oldtest", "test", "verify")
    }
    report["changes"] = {
        a + "_" + b: compare_panel(a, b)
        for a, b in (
            ("before", "after"),
            ("before", "isolated"),
            ("oldtest", "test"),
            ("test", "verify"),
        )
    }
    for path in ("florr", "color", "refined", "holdout"):
        report[path] = json.loads((DATA / (path + ".json")).read_text())
    if (DATA / "swap/score.json").is_file():
        report["swap"] = json.loads((DATA / "swap/score.json").read_text())
    if (multi36.DEST / "dense/scores.jsonl").is_file():
        for name in ("sparse", "dense"):
            report["panels"][name] = panel(name)
        report["changes"]["sparse_dense"] = compare_panel("sparse", "dense")
    if (DATA / "swap/fused-events.jsonl").is_file():
        from fused36 import audit

        report["fused_retest"] = {"main": audit(DATA), "swap": audit(DATA / "swap")}
    report["cursor_sha256"] = digest(HERE / "cursor36.safetensors")
    (HERE / "metrics36.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    )
    print(report["changes"])
    for k, v in report["panels"].items():
        print(k, v["scores"]["total"], v["diagnostics"], v["mean_ms"])


if __name__ == "__main__":
    run()
