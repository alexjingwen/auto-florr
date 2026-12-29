"""对比热图上分隔候选的梯度结构，兼容 AutoPlay 的 Cursor。"""

import json
import random

import cv2
import mlx.core as mx
import numpy as np


# 校准用的背景与 train_cursor36.validate 的第一个分组完全一致。
def calibration(t):
    r = random.Random(t.SEED)
    parts = [[], [], []]
    for batch in range(1, 5):
        d = t.LAB / f"batch{batch}"
        if batch == 4:
            reserve = {
                k["key"]
                for k in map(json.loads, (d / "scores.jsonl").read_text().splitlines())
                if not k["negative"] and not k["hit"]
            }
        for game in ("fleet", "forge", "raid"):
            pool = sorted(d.glob(game + "-*.png"))
            r.shuffle(pool)
            if batch == 4:
                pool = [p for p in pool if p.stem in reserve]
                parts[1].extend(pool[::2])
            else:
                parts[0].extend(pool[:32])
    r.shuffle(parts[0])
    r.shuffle(parts[1])
    assert len(parts[0]) == 288 and len(parts[1]) == 57
    return parts[1]


def descriptor(gray, x, y):
    patch = cv2.getRectSubPix(gray, (45, 45), (float(x), float(y))).astype(np.float32)
    gx = cv2.Sobel(patch, cv2.CV_32F, 1, 0)
    gy = cv2.Sobel(patch, cv2.CV_32F, 0, 1)
    g = np.stack((gx, gy), -1)
    return g


def compare(g, h):
    # 局部偏移解码可能存在亚像素误差，允许在小范围内对齐。
    return float(cv2.matchTemplate(h, g[4:-4, 4:-4], cv2.TM_CCORR_NORMED).max())


def consistency(net, gray, x, y):
    x = int(round(x))
    y = int(round(y))
    # 比较 4 像素步长的全部平移相位，观测模型对同一目标的预测一致性。
    loc = np.arange(30, 34)
    u, v = np.meshgrid(loc, loc)
    u, v = u.ravel(), v.ravel()
    ims = np.stack(
        [
            cv2.getRectSubPix(
                gray, (64, 64), (float(x - i + 31.5), float(y - j + 31.5))
            )
            for i, j in zip(u, v)
        ]
    )
    z = np.asarray(net(mx.array(ims[..., None])))
    a, b = np.divmod(z[..., 0].reshape(len(ims), -1).argmax(axis=1), z.shape[2])
    s, dx, dy = z[np.arange(len(ims)), a, b].T
    dist = np.hypot((b + dx) * 4 - u, (a + dy) * 4 - v)
    return (dist, s)


def scan(net, gray):
    z = net(mx.array(gray[None, ..., None]))[0]
    prob = float(mx.max(mx.softmax(z[:, :, 0].reshape(-1))).item())
    out = np.asarray(z)
    heat = out[:, :, 0].copy()
    peaks = []
    for _ in range(2):
        a, b = divmod(int(heat.argmax()), heat.shape[1])
        score = float(heat[a, b])
        dx, dy = out[a, b, 1:]
        x, y = float((b + dx) * 4), float((a + dy) * 4)
        heat[max(0, a - 12) : a + 13, max(0, b - 12) : b + 13] = -np.inf
        if not np.isfinite([score, x, y]).all():
            raise ValueError("光标候选非有限或不足两处")
        peaks.append((x, y, score))
    x, y, top = peaks[0]
    x2, y2, second = peaks[1]
    similarity = compare(descriptor(gray, x, y), descriptor(gray, x2, y2))
    first_votes = consistency(net, gray, x, y)
    other_votes = consistency(net, gray, x2, y2)
    return (x, y), (prob, top, second, similarity, first_votes, other_votes)


def count(votes):
    dist, scores = votes
    return int(np.count_nonzero((dist <= 4) & (scores >= 8)))


def accept(stats):
    prob, top, second, similarity, first, other = stats
    if not np.isfinite([prob, top, second, similarity]).all():
        return False
    return count(first) >= 8 and not (count(other) >= 8 and similarity >= 0.2)


def locate(net, bgr):
    """拒绝时两个位置返回 NaN，第三项保留原始 softmax，不需另加阈值。"""
    if min(bgr.shape[:2]) < 64:
        return float("nan"), float("nan"), 0.0
    try:
        pos, stats = scan(net, cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY))
    except ValueError:
        return float("nan"), float("nan"), 0.0
    if not accept(stats):
        return float("nan"), float("nan"), stats[0]
    return (*pos, stats[0])


def cases(t, holdout=False):
    net = t.load(t.WEIGHT)
    r = random.Random(t.SEED + (3 if holdout else 2))
    paths = t.backgrounds()[2] if holdout else calibration(t)
    for path in paths:
        bg = cv2.imread(str(path), 0)
        h, w = bg.shape
        corners = cv2.goodFeaturesToTrack(bg, 256, 0.02, 10).reshape(-1, 2)
        for kind in (*t.STYLES, "edge", "clutter", "blank", "duplicate"):
            im = bg.copy()
            style = kind if kind in t.STYLES else r.choice(t.STYLES)
            x, y = t.point(r, w, h, style, kind == "edge")
            if kind == "clutter":
                x, y = map(int, r.choice(corners))
            if kind != "blank":
                t.draw(im, x, y, style, r, kind in ("reticle", "duplicate"))
            if kind == "duplicate":
                t.draw(im, (x + w // 2) % w, (y + h // 2) % h, style, r, True)
            (px, py), stats = scan(net, im)
            yield kind, float(np.hypot(px - x, py - y)), stats


def main():
    import time

    import train_cursor36 as t

    t.init()
    version = "002fe7dc352981dfe2478e454e9d969f486de6f2ee2b0fcbc52c45e8c4cc744f"
    assert t.digest(t.WEIGHT) == version
    start = time.monotonic()
    rows = list(cases(t))
    elapsed = time.monotonic() - start
    assert len(rows) == 513
    methods = [
        ("不拒绝", lambda z: True),
        ("主峰 0.77", lambda z: z[0] >= 0.77),
        ("主峰 0.77 加次峰上限 12.5", lambda z: z[0] >= 0.77 and z[2] < 12.5),
        ("仅主峰平移一致", lambda z: count(z[4]) >= 8),
        ("双峰平移一致", lambda z: count(z[4]) >= 8 and count(z[5]) < 8),
        ("双峰平移一致加梯度相似度", accept),
    ]
    report = [
        "# Cursor36 平移一致性复验",
        "",
        "仅复用原训练的冻结权重与 Link32 第四批 57 张校准背景。按原种子、顺序及叠画方法生成 "
        "399 张单光标、57 张空图和 57 张双光标。没有打开原 56 张复核图和外部游戏画面。"
        "阈值通过下表同一批样本选择，所有数字均属校准成绩，实际泛化需独立验证。",
        "",
        "## 判据",
        "",
        "全屏热图选最高峰，在其横纵各 12 格范围外取第二个峰。每个候选周围裁 64 像素方窗，"
        "对齐卷积步长的全部 4×4 种像素相位，重复使用同一网络。在原图坐标下，"
        "局部最高响应与原候选相距不超过 4 像素、原始 logit 至少 8 的相位计一票。"
        "主峰须有至少 8 票。次峰也有至少 8 票时，进一步比较同一帧两个局部区域的 "
        "Sobel 水平和垂直梯度，允许各平移 4 像素，最大归一化互相关达到 0.20 时拒绝。"
        "比较样本均从当前帧提取，无预设图形、位置或界面参数。",
        "",
        "初步比较过全图峰差和梯度相关，随后尝试平移共识。候选局部响应门槛为 0、5、8、10、12、14、16，"
        "容差为 1.5、2、3、4 像素，主峰票数下限从 2 到 15，次峰从 1 到 6 及 8、10、12，"
        "相似度门槛为 0、0.15、0.20、0.30、0.40。按命中减四倍误定位和四倍误收，在并列最优中"
        "取主次票数相同且使用梯度证据的方案。",
        "",
        "## 校准结果",
        "",
        "| 方法 | 单光标命中 | 单光标误定位 | 单光标拒绝 | 空图误收 | 双光标误收 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, predicate in methods:
        scores = [(k, int(predicate(z)), d) for k, d, z in rows]
        m = t.metrics(scores, 0.5)
        b, c = [
            sum(k == target and p for k, p, d in scores)
            for target in ("blank", "duplicate")
        ]
        line = f"| {name} | {m['hit']}/399 | {m['wrong']} | {m['miss']} | {b}/57 | {c}/57 |"
        print(line)
        report.append(line)
    report += [
        "",
        "按叠画类别细分，每类均有 57 张。命中须误差不超过 8 像素。",
        "",
        "| 类别 | 命中 | 误定位 | 拒绝 |",
        "|---|---:|---:|---:|",
    ]
    for style in (*t.STYLES, "edge", "clutter"):
        m = t.metrics([(k, int(accept(z)), d) for k, d, z in rows if k == style], 0.5)
        report.append(f"| {style} | {m['hit']} | {m['wrong']} | {m['miss']} |")
    report += [
        "",
        "## 接口及局限",
        "",
        "用 `quality36.locate(net,bgr)`，返回热点横纵分量和原始全屏 softmax 置信度。"
        "拒绝返回两个 NaN，使用方须检查有限性。保留原置信度供记录，不再叠加 0.77。"
        "复现用 `python3 -B quality36.py`。",
        "",
        "此方法复用同一模型，在两个局部窗口上各追加 16 次小图预测，额外开销须实测。"
        "双光标若样式不同、过近、次峰被遮挡或未成为第二候选则可能误收。"
        "文字及其他高对比物体若跨平移仍稳定，也存在误收风险。",
        "",
        f"冻结权重 SHA-256 为 `{version}`。本次生成和复测共 {elapsed:.1f} 秒，"
        f"MLX 峰值 {mx.get_peak_memory() / 2**20:.1f} MiB，未统计整机开销。",
        "",
    ]
    (t.HERE / "quality36.md").write_text("\n".join(report), encoding="utf-8")


if __name__ == "__main__":
    main()
