"""Optional training augmentation. These are rendered text runs, not browser receipts."""

import numpy as np
from PIL import Image, ImageFont, ImageDraw
from pathlib import Path
import cv2

# Non-command neighbours. No test page or screenshot is consulted.
NEIGHBOURS = "设定 确实 认证 取回 消除 取出 连续 继承 续期 开局 开启 初始 回退 返航 重置 联机 链接 关机 闭合 退回 移出 暂存 停用 回复 修复 登入 加载 预备 准时 保留 存储 退队 重新 重启 加速 更新 刷新 返回键 已读 匹配 断开 复活 重生 出发 等待 登录 保存中 放弃 菜单 选择 购买 清空 删除 邀请 确保 打开 结束 取消键".split()

# Alternate one character. Also covers distractors that differ by a single stroke.
LOOKALIKES = dict(
    zip(
        "确定认取消继续开始返回重试连接关退闭出暂停恢复进加入准备保存设置飞船",
        "碓订讣职肖断读升抬还同量式莲按美迟闲击替亭快夏近如人淮各堡在役值风航",
    )
)


def training_tiles(words, wide=False, varied=False):
    fonts = Path("/System/Library/Fonts")
    faces = [
        (fonts / "STHeiti Medium.ttc", 1),
        (fonts / "STHeiti Light.ttc", 1),
        (fonts / "Supplemental/Arial Unicode.ttf", 0),
    ]
    faces.extend((fonts / "Supplemental/Songti.ttc", i) for i in [0, 1, 3, 6])
    assets = Path("/System/Library/AssetsV2/com_apple_MobileAsset_Font8")
    for name, ids in [("PingFang.ttc", [3, 11]), ("Kaiti.ttc", [0, 3])]:
        path = next(assets.glob("*/AssetData/" + name), fonts / name)
        if path.exists():
            faces.extend((path, i) for i in ids)
    if wide:
        faces.extend((fonts / "Hiragino Sans GB.ttc", i) for i in [0, 2])
        faces.append((fonts / "Supplemental/Songti.ttc", 4))
        face = next(assets.glob("*/AssetData/STFANGSO.ttf"), None)
        if face:
            faces.append((face, 0))
    if varied:
        for name, ids in [
            ("Yuanti", [0, 2, 4]),
            ("SimSong", [0, 1]),
            ("Libian", [0]),
            ("Hanzipen", [0, 2]),
            ("Hannotate", [0, 2]),
            ("PingFang", [7, 15, 19]),
            ("Kaiti", [5]),
        ]:
            file = next(assets.glob("*/AssetData/" + name + ".ttc"), None)
            if file:
                faces.extend((file, i) for i in ids)
    rng = np.random.default_rng(328)
    for path, index in faces:
        if not path.exists():
            continue
        for size in (13, 15, 17, 19, 21, 23, 25, 27, 29, 31):
            font = ImageFont.truetype(str(path), size, index=index)
            # Extra hard negatives alter one character independently. They
            # never introduce another command as a negative example.
            neighbours = NEIGHBOURS.copy()
            if wide:
                for word in words:
                    k = word[0] + words[rng.integers(len(words))][1]
                    l = words[rng.integers(len(words))][0] + word[1]
                    neighbours.extend(v for v in (k, l) if v not in words)
            if varied:
                for word in words:
                    k = LOOKALIKES.get(word[0], word[0]) + word[1]
                    l = word[0] + LOOKALIKES.get(word[1], word[1])
                    neighbours.extend(v for v in (k, l) if v not in words)
            for word in list(words) + neighbours:
                if len(word) != 2:
                    continue
                img = Image.new("L", (100, 60))
                ImageDraw.Draw(img).text((3, 3), word, 255, font=font)
                soft = np.asarray(img)
                mask = np.uint8(soft > rng.integers(87, 161)) * 255
                x, y, w, h = cv2.boundingRect(mask)
                if h < 8 or w < 1.49 * h or w > 2.64 * h:
                    continue
                t = np.stack([mask, soft], axis=2)[y : y + h, x : x + w]
                t = cv2.resize(t, (40, 20), interpolation=cv2.INTER_AREA)
                target = np.zeros(len(words), np.float32)
                if word in words:
                    target[words.index(word)] = 1
                yield t, target, np.ones_like(target), np.zeros(2, np.float32)
