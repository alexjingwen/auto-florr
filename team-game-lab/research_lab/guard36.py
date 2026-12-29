"""独立比较固定阈值与次峰门控。仅使用 train_cursor36 的独立校准和复核背景。"""

import cv2
import mlx.core as mx
import numpy as np

import train_cursor36 as t

PRIMARY = 0.77
RADIUS = 12  # 每格 4 像素
VERSION = "002fe7dc352981dfe2478e454e9d969f486de6f2ee2b0fcbc52c45e8c4cc744f"
TITLE = "## 双光标次峰复核"


def secondary(scores, row, col):
    """原始热图最高点周围各屏蔽 12 格，返回区域外最高原始 logit。"""
    heat = np.array(scores, copy=True)
    heat[
        max(0, row - RADIUS) : row + RADIUS + 1, max(0, col - RADIUS) : col + RADIUS + 1
    ] = -np.inf
    return float(heat.max())


def locate(net, bgr, limit):
    """与 button_actor.locate 输出兼容，未通过门控时用 NaN 标记不可派发。"""
    data = mx.array(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)[None, :, :, None])
    out = net(data)[0]
    idx = int(mx.argmax(out[:, :, 0]).item())
    row, col = divmod(idx, out.shape[1])
    prob = float(mx.softmax(out[:, :, 0].reshape(-1))[idx].item())
    other = secondary(np.asarray(out[:, :, 0]), row, col)
    if not (
        np.isfinite(prob) and np.isfinite(other) and prob >= PRIMARY and other < limit
    ):
        return float("nan"), float("nan"), prob
    dx, dy = out[row, col, 1:].tolist()
    return (col + dx) * 4, (row + dy) * 4, prob


def measure(rows, limit):
    samples = [
        (kind, prob if peak < limit else 0.0, dist) for kind, prob, dist, peak in rows
    ]
    counts = t.metrics(samples, PRIMARY)
    for name in ("blank", "duplicate"):
        counts[name] = sum(k == name and p >= PRIMARY for k, p, _ in samples)
    return counts


def calibrate(rows):
    def score(lim):
        c = measure(rows, lim)
        return c["hit"] - 4 * (c["wrong"] + c["false"]), -c["false"], c["hit"], -lim

    return max([i / 4 for i in range(-200, 201)] + [float("inf")], key=score)


def main():
    t.init()
    if t.digest(t.WEIGHT) != VERSION:
        raise ValueError("需要复核指定版本的光标模型")
    models = {"new": t.load(t.WEIGHT)}
    _, dev, holdout = t.backgrounds()
    cal = t.validate(dev, models, t.SEED + 2, secondary=secondary)["new"]
    limit = calibrate(cal)
    print("chosen", limit, measure(cal, limit), flush=True)
    check = t.validate(holdout, models, t.SEED + 3, secondary=secondary)["new"]
    lines = [
        TITLE,
        "",
        "保持同一份冻结权重与原有单光标置信度下限 0.77。先在热图上按最高分定位，"
        "屏蔽以最高点为中心、横纵各向外 12 格的区域。每格对应 4 像素。"
        "最高点之外的第二处强反应按原始分数判定，未经 softmax 归一化。",
        "",
        f"次峰原始分数须小于 **{limit:g}**。在 57 张校准背景上，枚举 −50 至 50，"
        "步长 0.25，并包含不开门控的对照。沿用命中减四倍误判的收益，同分优先减少负例错误接收，"
        "再优先保留命中、取较低门槛。固定参数后才计算 56 张复核背景的门控效果。",
        "",
        "| 阶段 | 次峰拦截 | 单光标命中 | 单光标误定位 | 单光标拒绝 | 无光标误接收 | 双光标误接收 |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for name, rows, n in [("校准", cal, len(dev)), ("复核", check, len(holdout))]:
        for label, lim in [("关闭", float("inf")), ("开启", limit)]:
            m = measure(rows, lim)
            print(name, label, dict(m), flush=True)
            lines.append(
                f"| {name} | {label} | {m['hit']}/{7 * n} | {m['wrong']} | "
                f"{m['miss']} | {m['blank']}/{n} | {m['duplicate']}/{n} |"
            )
    lines.extend(
        [
            "",
            "本次沿用上文的同一批复核背景，属于后续诊断，不是另一次独立盲测。"
            "双光标按同样式、远距离生成。间隔小于屏蔽区域的多个热点、严重遮挡或缺失光标仍可能漏拒。"
            "本门槛依赖权重与灰度预处理，不能直接套到其他光标网络。"
            "复现时在训练和单阈值复核完成后运行 `python3 -B guard36.py`。",
            "",
        ]
    )
    report = t.HERE / "train36.md"
    current = report.read_text(encoding="utf-8").partition(TITLE)[0].rstrip()
    report.write_text(current + "\n\n" + "\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
