"""独立小型光标定位训练。背景限 Link32 采集训练批，标签来自叠画，不加载浏览器。"""

import argparse
import hashlib
import json
import os
import random
import resource
import sys
import time
from collections import Counter
from pathlib import Path

import cv2
import mlx.core as mx
import mlx.nn as nn
import numpy as np
from mlx.optimizers import AdamW

HERE = Path(__file__).resolve().parent
APP = HERE.parents[1] / "AutoPlay"
if not APP.is_dir():
    APP = HERE.parent
sys.path.insert(0, str(APP))
from button_actor import Cursor
from compact_act_server import check_memory

LAB = Path(os.environ.get("LUMINE_RUNS", HERE.parent)).resolve() / "link32"
if not LAB.is_dir():
    LAB = HERE.parent / "panel_lab"
OLD = Path.home() / ".dsh/team-game/training/buttons226/cursor.safetensors"
WEIGHT = HERE / "cursor36.safetensors"
SEED = 36092
SIDE = 128
STYLES = ("arrow", "reticle", "pointer", "cross", "ring")
START = time.monotonic()


def backgrounds():
    # 只从 Link32 读取。第四批仅用采集器失手的背景，排除曾抽取的得分和缺失题。
    r = random.Random(SEED)
    parts = [[], [], []]
    seen = set()
    for batch in range(1, 5):
        folder = LAB / f"batch{batch}"
        if batch == 4:
            with (folder / "scores.jsonl").open() as f:
                reserve = {
                    d["key"]
                    for d in map(json.loads, f)
                    if not d["negative"] and not d["hit"]
                }
        for game in ("fleet", "forge", "raid"):
            pool = sorted(folder.glob(game + "-*.png"))
            r.shuffle(pool)
            if batch == 4:
                pool = [p for p in pool if p.stem in reserve]
            target = 32 if batch < 4 else len(pool)
            picked = []
            for p in pool:
                d = hashlib.sha256(p.read_bytes()).digest()
                if d in seen:
                    continue
                seen.add(d)
                picked.append(p)
                if len(picked) == target:
                    break
            if len(picked) != target:
                raise ValueError(f"采集背景不足 {batch} {game}")
            if batch < 4:
                parts[0].extend(picked)
            else:
                parts[1].extend(picked[::2])
                parts[2].extend(picked[1::2])
    for group in parts:
        r.shuffle(group)
    return parts


def draw(im, x, y, style, r, standard=False):
    if style == "arrow":
        for color, width in ((0, 4), (255, 2)):
            for ax, ay, bx, by in ((0, 0, 5, 14), (0, 0, 13, 6), (4, 4, 15, 15)):
                cv2.line(im, (x + ax, y + ay), (x + bx, y + by), color, width)
        return
    radius = 10 if standard else r.choice([7, 8, 9, 10, 10, 11, 12, 13])
    color = 255 if standard or r.random() < 0.83 else 15
    thick = 3 if standard else r.choice([2, 2, 3, 3, 4])
    if style == "pointer":
        polygon = np.float32(
            [[0, 0], [1, 20], [6, 15], [10, 23], [14, 21], [10, 13], [18, 12]]
        )
        coords = np.rint(polygon * (radius / 10)).astype("int32") + np.int32([x, y])
        cv2.polylines(im, [coords], True, 255 - color, 3, cv2.LINE_AA)
        cv2.fillPoly(im, [coords], color, cv2.LINE_AA)
        return
    if style in ("reticle", "ring"):
        extent = radius + 5
        a, b = max(0, x - extent), max(0, y - extent)
        patch = im[b : y + extent + 1, a : x + extent + 1]
        yy, xx = np.ogrid[b : b + len(patch), a : a + patch.shape[1]]
        distance = np.hypot(xx - x + 0.5, yy - y + 0.5)
        alpha = np.clip(0.5 + thick / 2 - np.abs(distance - radius), 0, 1)
        patch[:] = np.rint(patch * (1 - alpha) + color * alpha)
    if style in ("reticle", "cross"):
        gap = radius + 2 if style == "reticle" else r.choice([0, 2, 4])
        reach = gap + (8 if style == "reticle" else radius + 2)
        half = 1 if standard or r.random() < 0.8 else 2
        for sign in (-1, 1):
            lo, hi = sorted((sign * gap, sign * reach))
            cv2.rectangle(im, (x + lo, y - half), (x + hi - 1, y + half - 1), color, -1)
            cv2.rectangle(im, (x - half, y + lo), (x + half - 1, y + hi - 1), color, -1)


def point(r, w, h, style, edge=False):
    x, y = r.randrange(w), r.randrange(h)
    if edge:
        d = r.randrange(2, 14)
        return r.choice([(d, y), (x, d), (w - 1 - d, y), (x, h - 1 - d)])
    return r.randrange(19, w - 23), r.randrange(19, h - 23)


def make(paths):
    r = random.Random(SEED + 1)
    n = len(paths) * 32
    images = np.empty((n, SIDE, SIDE, 1), np.uint8)
    labels = []
    for i, path in enumerate(paths):
        if i % 64 == 0:
            check_memory()
        bg = cv2.imread(str(path), 0)
        h, w = bg.shape
        for j in range(32):
            u, v = r.randrange(w - SIDE), r.randrange(h - SIDE)
            im = images[i * 32 + j, :, :, 0]
            im[:] = bg[v : v + SIDE, u : u + SIDE]
            style = r.choice(("arrow", "arrow", "reticle", "reticle", *STYLES))
            if r.random() < 0.24:
                p = (r.randrange(80), r.randrange(80))
                cv2.putText(
                    im, r.choice(("Play", "88", "Retry", "E")), p, 0, 0.6, 247, 2
                )
            x, y = point(r, SIDE, SIDE, style, r.random() < 0.14)
            if j < 3:
                labels.append((0, 0, 0, 0))
            else:
                draw(im, x, y, style, r, j % 4 == 0)
                labels.append((y // 4 * (SIDE // 4) + x // 4, x % 4 / 4, y % 4 / 4, 1))
    return mx.array(images), mx.array(labels, dtype=mx.float32)


def loss(model, x, labels):
    out = model(x).reshape(len(x), -1, 3)
    scores = out[:, :, 0]
    target = out[mx.arange(len(x)), labels[:, 0].astype(mx.int32)]
    pos = mx.logsumexp(scores, axis=1) - target[:, 0]
    off = mx.sum((target[:, 1:] - labels[:, 1:3]) ** 2, axis=1)
    # 无指针画面上的空间预测应平坦，避免强迫模型选择高亮字符。
    neg = (
        mx.logsumexp(scores, axis=1)
        - mx.mean(scores, axis=1)
        - np.log(scores.shape[1]).item()
    )
    return mx.mean(mx.where(labels[:, 3] > 0, pos + off, 0.3 * neg))


def train(paths, epochs):
    mx.random.seed(SEED)
    rng = np.random.default_rng(SEED)
    model = Cursor()
    data, labels = make(paths)
    mx.eval(data, labels)
    print("prepared", len(data), round(time.monotonic() - START, 1), flush=True)
    opt = AdamW(0.002)
    step = nn.value_and_grad(model, loss)
    for epoch in range(1, epochs + 1):
        check_memory()
        if epoch == 10:
            opt.learning_rate = 0.0008
        values = []
        order = rng.permutation(len(data))
        for i in range(0, len(data), 64):
            ids = mx.array(order[i : i + 64])
            val, grad = step(model, data[ids], labels[ids])
            opt.update(model, grad)
            mx.eval(model.parameters(), opt.state, val)
            values.append(val.item())
        if not np.all(np.isfinite(values)):
            raise ValueError("loss")
        print(
            epoch,
            round(np.mean(values), 5),
            round(time.monotonic() - START, 1),
            round(mx.get_peak_memory() / 2**20),
            flush=True,
        )
    model.save_weights(str(WEIGHT))


def init():
    check_memory()
    cv2.setNumThreads(1)
    mx.set_cache_limit(96 * 2**20)
    mx.set_memory_limit(1536 * 2**20)


def validate(paths, models, seed, *, secondary=None):
    results = {name: [] for name in models}
    r = random.Random(seed)
    for i, path in enumerate(paths):
        if not i % 16:
            check_memory()
        bg = cv2.imread(str(path), 0)
        h, w = bg.shape
        corners = cv2.goodFeaturesToTrack(bg, 256, 0.02, 10).reshape(-1, 2)
        views = []
        targets = []
        for kind in (*STYLES, "edge", "clutter", "blank", "duplicate"):
            im = bg.copy()
            style = kind if kind in STYLES else r.choice(STYLES)
            x, y = point(r, w, h, style, kind == "edge")
            if kind == "clutter":
                x, y = map(int, r.choice(corners))
            if kind != "blank":
                draw(im, x, y, style, r, kind in ("reticle", "duplicate"))
            if kind == "duplicate":
                draw(im, (x + w // 2) % w, (y + h // 2) % h, style, r, True)
            views.append(im)
            targets.append((kind, x, y))
        for start in range(0, len(views), 3):
            batch = mx.array(np.stack(views[start : start + 3])[..., None])
            for name, net in models.items():
                z = net(batch)
                flat = z.reshape(len(batch), -1, 3)
                idx = mx.argmax(flat[:, :, 0], axis=1)
                pos = mx.arange(len(batch))
                offsets = flat[pos, idx, 1:]
                confidence = mx.softmax(flat[:, :, 0], axis=1)[pos, idx]
                mx.eval(idx, offsets, confidence)
                for j, (loc, (a, b), prob) in enumerate(
                    zip(idx.tolist(), offsets.tolist(), confidence.tolist())
                ):
                    case, x, y = targets[start + j]
                    row, col = divmod(loc, z.shape[2])
                    error = np.hypot((col + a) * 4 - x, (row + b) * 4 - y)
                    result = case, prob, float(error)
                    if secondary:
                        result += (secondary(np.asarray(z[j, :, :, 0]), row, col),)
                    results[name].append(result)
        if not (i + 1) % 32:
            print("checked", i + 1, round(time.monotonic() - START, 1), flush=True)
    return results


def metrics(data, threshold):
    c = Counter()
    for kind, prob, dist in data:
        if kind in ("blank", "duplicate"):
            c["false" if prob >= threshold else "refused"] += 1
        elif prob < threshold:
            c["miss"] += 1
        else:
            c["hit" if dist <= 8 else "wrong"] += 1
    return c


def calibrate(data):
    def value(t):
        c = metrics(data, t)
        return c["hit"] - 4 * (c["wrong"] + c["false"]), -c["false"], -t

    return max([i / 100 for i in range(100)] + [0.995, 0.999], key=value)


def load(file):
    net = Cursor()
    net.load_weights(str(file))
    net.eval()
    return net


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def report(parts):
    train_bg, dev, check = parts
    nets = {"Cursor36": load(WEIGHT), "Cursor226": load(OLD)}
    cal = validate(dev, {"Cursor36": nets["Cursor36"]}, SEED + 2)["Cursor36"]
    negatives = {"blank", "duplicate"}
    unique = calibrate([r for r in cal if r[0] not in negatives])
    mixed = calibrate(cal)
    print("thresholds", unique, mixed, flush=True)
    holdout = validate(check, nets, SEED + 3)
    lines = [
        "# Cursor36 光标定位与拒绝校准",
        "",
        "训练对象为 AutoPlay 的 Cursor 小型卷积网络，输入为单张全屏灰度图，"
        "按 button_actor.locate 的热点及偏移解码，输出接口保持兼容。"
        "本实验只定位光标，未测文字识别、按钮点击、游戏得分或重连。",
        "",
        "## 样本和复核方法",
        "",
        f"- 仅从 Link32 的 batch1、batch2、batch3 选择 {len(train_bg)} 张浏览器背景。"
        "每个批次的舰队、锻造和远征各 32 张。每张生成 32 个 128×128 训练窗口，"
        "共 9,216 个，其中 864 个没有光标，鼓励模型在无光标图上给出平坦分布。",
        "- 训练指针包含原操作链斜线箭头、环形准星、实心箭头、十字和圆环。"
        "随机变化粗细、明暗、尺寸和边界截断，并加入文字干扰。仅生成器保留热点作监督。",
        f"- 第四批只取有目标但原采集器未得分的背景，按游戏分别洗牌、交错分出 "
        f"{len(dev)} 张校准和 {len(check)} 张复核图。排除该批得分及缺失题，避免复用旧开发样本。"
        "三个集合按原图文件 SHA-256 去重。不读取其他实验的测试图、开发图或预测结果。",
        "- 每张背景叠画五种单光标各一次，另加边缘截断、局部高对比干扰各一次，"
        "以及无光标、两个光标各一次。复核使用完整原始分辨率。局部高对比条件从视觉角点取样，"
        "不保证恰好遮住文字。相同背景上的多种叠画相关，不能按独立游戏局数解释。",
        "- 位置误差不超过 8 像素才算命中。阈值以下拒绝，其他单光标样本算误定位。"
        "无光标和双光标期望拒绝。校准以命中减四倍误定位和四倍错误接收为准，"
        "同分先选错误接收更少、再选较低阈值。阈值候选为 0 至 0.99 每隔 0.01 一档，另有 0.995 与 0.999。",
        "",
        "## 校准和独立全屏复核",
        "",
        f"明确只有一个可见光标时，建议比较峰值置信度是否至少为 **{unique:g}**。"
        f"包含无光标、双光标时按同一收益选出 {mixed:g}。以下列出不同门槛的原始计数。",
        "",
        "| 阶段 | 版本 | 阈值 | 单光标命中 | 单光标误定位 | 单光标拒绝 | 无光标误接收 | 双光标误接收 |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for phase, name, data, n, levels in (
        ("校准", "Cursor36", cal, len(dev), [0, 0.75, unique, mixed]),
        ("复核", "Cursor226", holdout["Cursor226"], len(check), [0, unique]),
        ("复核", "Cursor36", holdout["Cursor36"], len(check), [0, 0.75, unique, mixed]),
    ):
        for t in sorted(set(levels)):
            m = metrics(data, t)
            a, b = [
                sum(k == g and p >= t for k, p, _ in data)
                for g in ("blank", "duplicate")
            ]
            assert m["hit"] + m["wrong"] + m["miss"] == n * 7 and m["false"] == a + b
            lines.append(
                f"| {phase} | {name} | {t:g} | {m['hit']}/{7 * n} | {m['wrong']} | "
                f"{m['miss']} | {a}/{n} | {b}/{n} |"
            )
    lines.extend(
        [
            "",
            f"以下每种单光标各有 {len(check)} 张独立复核背景。",
            "",
            f"| 光标 | 旧版无门槛命中 | 新版无门槛命中 | 新版 {unique:g} 命中 | 误定位 | 拒绝 |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for style, name in zip(
        (*STYLES, "edge", "clutter"),
        ("斜线箭头", "白色环形准星", "实心箭头", "十字", "圆环", "边缘", "高对比干扰"),
    ):
        group = {k: [r for r in rows if r[0] == style] for k, rows in holdout.items()}
        old, new = group["Cursor226"], group["Cursor36"]
        m = metrics(new, unique)
        lines.append(
            f"| {name} | {metrics(old, 0)['hit']} | {metrics(new, 0)['hit']} | "
            f"{m['hit']} | {m['wrong']} | {m['miss']} |"
        )
    lines.extend(
        [
            "",
            "空间 softmax 的峰值只度量最强热点的相对突出程度。双光标可能出现单个强峰，"
            "即使收紧门槛也会误接收。无法保证光标唯一时，不建议只凭这个分数触发点击。"
            "上线前还需针对真实界面做独立测试，保留原控件和前后帧复核。",
            "",
            "## 复现",
            "",
            "固定随机种子 36092，AdamW 每批 64 个窗口，共 16 轮，前 9 轮学习率 0.002，"
            "后 7 轮为 0.0008。原版权重使用本机 buttons226 目录下的 cursor.safetensors。"
            "模型 36 从随机初始化训练，旧网络只用于独立复核。",
            "",
            "首次训练实测从数据准备到第 16 轮结束共 64.3 秒，MLX 峰值约 540 MiB，"
            "首轮平均损失为 1.39379，末轮为 0.06163。数值为单次训练记录，不代表整机占用。",
            "",
            f"- 新权重 SHA-256 为 `{digest(WEIGHT)}`。",
            f"- 对照权重 SHA-256 为 `{digest(OLD)}`。",
            "- 使用带 MLX、NumPy 和 OpenCV 的 Python 运行 `python3 -B train_cursor36.py`。"
            "只复核已有权重可加 `--evaluate-only`。",
            "",
        ]
    )
    (HERE / "train36.md").write_text("\n".join(lines), encoding="utf-8")
    print(
        "done",
        metrics(holdout["Cursor36"], unique),
        "peak MiB",
        round(mx.get_peak_memory() / 2**20),
        "RSS MiB",
        round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evaluate-only", action="store_true")
    args = parser.parse_args()
    init()
    parts = backgrounds()
    if not args.evaluate_only:
        train(parts[0], 16)
        mx.clear_cache()
    report(parts)
