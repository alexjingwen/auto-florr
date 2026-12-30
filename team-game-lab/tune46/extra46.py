"""Broader instruction contrasts, with historical grid and drag demonstrations."""

from train46 import gesture, records, features_at, cache, key, np


def extra(old):
    rng = np.random.default_rng(4617)
    rows = [r for r in records("run1") if r["episode"][:2] in ("00", "01")]
    views = list({key(r): cache(r) for r in rows}.values())

    def sample():
        return features_at(rng.choice(views))

    for d, k in zip("上下左右", ["Up", "Down", "Left", "Right"]):
        for p in (
            f"按下 Arrow{k} 切换轨道",
            f"按{d}方向键移动蓝框",
            f"按方向键往{d}走",
            f"向{d}按方向键",
            f"按向{d}键移动",
            f"点按方向键{d}",
            f"向{d}换道",
            f"按{d}键移动光标",
            f"Arrow{k}",
            f"按一下{d}方向键",
            f"按下{d}键操作",
            f"按向{d}键切换路线",
        ):
            for _ in range(5):
                yield *sample(), p, [0, 0], gesture(k), None, "contrast"
    for k, phrases in [
        ("A", "按A向左移动|按A左移|按下A键"),
        ("D", "按D右移|按D向右移动|按下D键"),
        ("Space", "按空格键|按一下空格|空格键跳跃"),
        ("LB", "单击鼠标左键|原地单击|点一下左键"),
        ("", "先等待|不动|保持静止"),
    ]:
        for p in phrases.split("|"):
            for _ in range(5):
                yield *sample(), p, [0, 0], gesture(k), None, "contrast"
    for e in old:
        g = e[-1]
        if g == "mine" and any(e[5]) and any(e[4]):
            yield (
                *e[:3],
                str(
                    rng.choice(
                        [
                            "单击一个暗色方块",
                            "点击一个未打开的暗格",
                            "点击未选中的一格",
                            "点击安全区未翻开的格子",
                            "寻找未翻开的暗色格子并点击",
                        ]
                    )
                ),
                *e[4:],
            )
        if g in ("held", "dock", "harbor") and any(e[4]) and rng.random() < 0.48:
            yield (
                *e[:3],
                str(
                    rng.choice(
                        [
                            "拖动飞船到圆圈",
                            "继续按住飞船移向绿色圆圈",
                            "拖动青色飞船进入绿色圆圈",
                            "继续拖动飞船到港口",
                        ]
                    )
                ),
                *e[4:],
            )
