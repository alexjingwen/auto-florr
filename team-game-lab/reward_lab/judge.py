"""独立离线复测，输入每行包含 tag、id、raw。无需启动浏览器或推理模型。"""

import argparse
from collections import Counter, defaultdict
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
LAB = HERE.parent / "evaluation_lab"
if not LAB.is_dir():
    LAB = HERE.parent / "scope33"
sys.path.insert(0, str(LAB))
from actions import score
from real import compare
from panels import WORDS
from lumine_protocol import parse_action
from team_vision import packet

# 冻结清单由 169 个 (id, frame, goal) 计算。132 个浏览器画面均为该分辨率。
MANIFEST = "d5f540a9fcb51208e7edc6c17c79074971832223fc7b1f5b6e9cbe9307cf2b93"
WIDTH, HEIGHT = 1396, 865
BUTTONS = ("LB", "RB", "MB")
SIMILAR = "确认 确定 取回 继承 开启 返航 重连 连接 重连 关机 退回 暂存 回复 加入 进入 预备 存储 设定".split()


def read_rows(path):
    with path.open(encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except ValueError as exc:
                raise ValueError(f"{path.name} 第 {i} 行 JSON 无效") from exc
            if not isinstance(obj, dict):
                raise ValueError(f"{path.name} 第 {i} 行需要对象")
            yield obj


def load_cases(path):
    rows = {}
    manifest = []
    for r in read_rows(path):
        if r["domain"] not in ("native", "menus", "reference"):
            continue
        uid, detail = r["id"], r["detail"]
        if uid in rows:
            raise ValueError(f"评测清单重复 ID {uid}")
        rows[uid] = r
        goal = detail["case"]["goal"] if "case" in detail else detail["goal"]
        manifest.append((uid, r["frame"], goal))
    digest = hashlib.sha256(json.dumps(sorted(manifest), ensure_ascii=False).encode())
    if digest.hexdigest() != MANIFEST:
        raise ValueError("评测清单与冻结的 169 条输入不一致")
    return rows


@lru_cache(maxsize=132)
def _geometry(seed, scene, icon):
    """仅供评分。依照 evaluation_lab/arena.html 还原判定区域，不传给模型。"""

    def rand():
        nonlocal seed
        seed = (seed * 1664525 + 1013904223) & 0xFFFFFFFF
        return seed / 2**32

    def point():
        return (
            math.floor(WIDTH * (0.13 + 0.74 * rand()) + 0.5),
            math.floor(HEIGHT * (0.22 + 0.56 * rand()) + 0.5),
        )

    for _ in range(150 * 3):
        rand()
    start = point()
    for _ in range(300):
        target = point()
        if math.dist(start, target) > 210:
            break
    if scene == "menu":
        choices = [SIMILAR[WORDS.index(icon)], icon + "中", "已" + icon, icon]
        while len(choices) < 6:
            word = WORDS[int(rand() * len(WORDS))]
            if word not in choices:
                choices.append(word)
        for j in range(5, 0, -1):
            n = int(rand() * (j + 1))
            choices[n], choices[j] = choices[j], choices[n]
        for j, word in enumerate(choices):
            x = math.floor((j % 3 + 0.5) * WIDTH / 3 + (rand() - 0.5) * 18 + 0.5)
            y = math.floor(
                (0.32 if j < 3 else 0.68) * HEIGHT + (rand() - 0.5) * 35 + 0.5
            )
            if word == icon:
                target = x, y
                break
            rand()  # 明暗底色
            rand()  # 字号
    return start, target


def _proxy_events(cmd, start, end):
    """按 gameInput 的切片、松按顺序和连续拖放规则模拟事件。"""
    slices = cmd["keys"]
    span = None
    if start != end:
        for i, part in enumerate(slices):
            for button in BUTTONS:
                if button not in part:
                    continue
                stop = i + 1
                while stop < len(slices) and button in slices[stop]:
                    stop += 1
                if stop - i >= 2:
                    span = i, stop
                    break
            if span:
                break
    events, held = [], []
    pt = start if span else end
    elapsed = 0

    def emit(name, key=None):
        events.append(dict(name=name, key=key, t=elapsed, x=pt[0], y=pt[1]))

    if start != end and not span:
        emit("mousemove")
    wheel = cmd.get("wheel", 0)
    if wheel:
        emit("wheel", 1 if wheel > 0 else -1)
    for i, part in enumerate([*slices, []]):
        for key in reversed(held.copy()):
            if key not in part:
                emit("mouseup" if key in BUTTONS else "keyup", key)
                held.remove(key)
        for key in part:
            if key not in held:
                emit("mousedown" if key in BUTTONS else "keydown", key)
                held.append(key)
        if span and span[0] <= i < span[1]:
            ratio = (i + 1 - span[0]) / (span[1] - span[0])
            pt = tuple(
                math.floor(a + (b - a) * ratio + 0.5) for a, b in zip(start, end)
            )
            emit("mousemove")
        elapsed += 33
    return events


def proxy_score(case, cmd):
    if cmd is None:
        return "invalid"
    scene = case["scene"]
    start, target = _geometry(case["seed"], scene, case["icon"])
    end = start[0] + cmd["dx"], start[1] + cmd["dy"]
    if not (0 <= end[0] < WIDTH and 0 <= end[1] < HEIGHT):
        return "invalid"
    events = _proxy_events(cmd, start, end)
    down = next((e for e in events if e["name"] == "mousedown"), None)
    up = next((e for e in events if e["name"] == "mouseup"), None)
    last = next((e for e in reversed(events) if e["name"] == "mousemove"), None)

    def near(e, center, radius):
        return e is not None and math.dist((e["x"], e["y"]), center) <= radius

    def menu(e):
        return (
            scene == "menu"
            and e is not None
            and e["key"] == "LB"
            and abs(e["x"] - target[0]) < 94
            and abs(e["y"] - target[1]) < 34
        )

    inside = (
        menu(down) and menu(up) if scene.startswith("menu") else near(down, target, 39)
    )
    receipt = dict(
        events=events,
        inside=inside,
        grab=near(down, start, 31),
        drop=near(up, target, 39),
        aimed=near(last, target, 39),
    )
    return score(
        dict(status="valid", scenario=case, cmd=cmd, receipt=receipt), "native"
    )


def decode(raw):
    try:
        return packet(parse_action(raw))
    except ValueError:
        return None


def decide(row, cmd):
    d = row["detail"]
    if row["domain"] == "reference":
        reason = compare(cmd, d["reference"])
    else:
        reason = proxy_score(d["case"], cmd)
    if reason == "invalid":
        return reason, "invalid"
    if reason == "idle":
        return reason, "idle_required"
    if reason in ("ok", "match"):
        return reason, "correct_active" if d.get(
            "requires_action", True
        ) else "correct_wait"
    return reason, "wrong"


def summary(counter):
    counts = {
        name: counter[name]
        for name in (
            "correct_active",
            "correct_wait",
            "idle_required",
            "invalid",
            "wrong",
            "missing",
        )
    }
    correct = counts["correct_active"] + counts["correct_wait"]
    total = sum(counts.values())
    return dict(
        expected=total,
        evaluated=total - counts["missing"],
        correct=correct,
        idle=counts["idle_required"] + counts["correct_wait"],
        **counts,
    )


def evaluate(cases, predictions, *, details=False, allow_partial=False):
    """predictions 是按 ID 索引的解析后动作。缺失和非法包分别计数。"""
    counts = defaultdict(Counter)
    reasons = Counter()
    items = []
    if set(predictions) - cases.keys():
        raise ValueError("存在清单之外的 ID")
    if len(predictions) != len(cases) and not allow_partial:
        raise ValueError(
            f"模型只覆盖 {len(predictions)}/{len(cases)} 条，阶段性统计请加 --allow-partial"
        )
    for uid, row in cases.items():
        domain = row["domain"]
        action = row["detail"].get("requires_action", True)
        group = domain + ("_act" if action else "_wait")
        scene = domain + "/" + row["scenario"]
        if uid in predictions:
            why, result = decide(row, predictions[uid])
        else:
            why = result = "missing"
        reasons[why] += 1
        for key in ("overall", domain, group, scene):
            counts[key][result] += 1
        if details:
            items.append(
                dict(id=uid, group=group, scene=scene, result=result, reason=why)
            )

    def table(match):
        return {key: summary(counts[key]) for key in sorted(counts) if match(key)}

    report = dict(
        overall=summary(counts["overall"]),
        groups=table(lambda k: k.endswith(("_act", "_wait")) and "/" not in k),
        domains=table(lambda k: k in ("native", "menus", "reference")),
        scenarios=table(lambda k: "/" in k),
        reasons=dict(sorted(reasons.items())),
    )
    if details:
        report["details"] = items
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "predictions", type=Path, nargs="*", help="模型输出 JSONL，可传多个文件"
    )
    parser.add_argument(
        "--evaluation", type=Path, default=LAB / "snapshot/evaluation.jsonl"
    )
    parser.add_argument(
        "--baseline", action="store_true", help="按相同离线指标重算原始首包"
    )
    parser.add_argument(
        "--allow-partial", action="store_true", help="保留未跑完的标签并明列缺失数"
    )
    parser.add_argument(
        "--details", action="store_true", help="列出每题判定，不输出原始动作"
    )
    args = parser.parse_args()
    try:
        cases = load_cases(args.evaluation)
        models = defaultdict(dict)
        for path in args.predictions:
            for row in read_rows(path):
                tag, uid = row["tag"], row["id"]
                if not isinstance(tag, str) or not tag.strip() or uid not in cases:
                    raise ValueError("模型名或 ID 无效")
                if uid in models[tag]:
                    raise ValueError(f"{tag} 的 ID 重复 {uid}")
                models[tag][uid] = decode(row["raw"])
        if args.baseline:
            if "snapshot" in models:
                raise ValueError("snapshot 已保留给历史基线")
            models["snapshot"] = {
                uid: r["detail"]["packet"] for uid, r in cases.items()
            }
        if not models:
            raise ValueError("请指定至少一个非空预测文件或 --baseline")
        tags = {}
        for tag, predictions in models.items():
            try:
                tags[tag] = evaluate(
                    cases,
                    predictions,
                    details=args.details,
                    allow_partial=args.allow_partial,
                )
            except ValueError as exc:
                raise ValueError(f"{tag} · {exc}") from exc
        print(
            json.dumps(
                dict(
                    metric="offline_proxy",
                    notes=[
                        "native 和 menus 按固定画布与 33 毫秒切片模拟命中和按住时间，无浏览器回执。",
                        "reference 按历史动作相似性计分，属于开发参考，不能推断实战胜率。",
                        "idle 含正确等待，idle_required 为该操作时停手。wrong 为有效非空误操作。",
                        "evaluated = correct + idle_required + invalid + wrong。missing 单独统计。",
                    ],
                    tags=tags,
                ),
                ensure_ascii=False,
                indent=2,
            )
        )
    except (OSError, KeyError, ValueError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
