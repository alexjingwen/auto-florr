"""高密度界面仅保留重复出现的同尺寸外层卡片。"""

from color36 import color_boxes


def cards(image):
    boxes = color_boxes(image, limit=96)
    # 同一控件可能包含边框、图标、文字等多个嵌套区。先保留外层，再比较重复尺寸。
    outer = []
    for box in boxes:
        x, y, w, h = box
        if not any(
            w * h < a * b * 0.8 and u < x + w / 2 < u + a and v < y + h / 2 < v + b
            for u, v, a, b in boxes
        ):
            outer.append(box)

    def similar(r, s):
        return all(min(a, b) >= 0.78 * max(a, b) for a, b in zip(r[2:], s[2:]))

    keep = [r for r in outer if sum(similar(r, s) for s in outer) >= 3]
    return keep if 3 <= len(keep) <= 12 else []
