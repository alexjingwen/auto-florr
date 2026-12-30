import numpy as np


def surroundings(s):
    nearby = {}
    a = s["yaw"]
    for b in s["blocks"]:
        x, y, z = [b[k] for k in "xyz"]
        forward = -x * np.sin(a) - z * np.cos(a)
        right = x * np.cos(a) - z * np.sin(a)
        sector = (
            ["前", "右前", "右", "右后", "后", "左后", "左", "左前"][
                round(np.arctan2(right, forward) * 4 / np.pi) % 8
            ]
            if x or z
            else "原地"
        )
        layer = "上" if y >= 1 else "脚边" if y == 0 else "下"
        distance = np.hypot(x, z)
        name = b["name"]
        key = (name, sector, layer)
        nearby[key] = min(distance, nearby.get(key, np.inf))
    return {
        str(k): [
            d + h + ("近" if r <= 2 else "远")
            for (name, d, h), r in nearby.items()
            if k == name
        ]
        for k in sorted(set(k[0] for k in nearby))
    }
