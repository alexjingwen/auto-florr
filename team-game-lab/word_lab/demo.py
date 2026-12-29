"""只供采集演示。输入为无标注的 BGR 整帧和任务文字，评估阶段禁止导入。"""

from functools import lru_cache
from pathlib import Path
import re

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

WORDS = ("确定", "确认", "取消", "继续", "开始", "返回", "飞船")
# 相似的二字词也参与竞争。长词按整个词组的宽高比排除，不能取局部匹配。
_OTHER = (
    "设定",
    "确实",
    "认证",
    "取回",
    "消除",
    "取出",
    "连续",
    "继承",
    "续期",
    "开局",
    "开启",
    "初始",
    "回退",
    "返航",
    "回返",
)
_LEXICON = WORDS + _OTHER


def _feature(mask):
    """用完整字组构造轮廓，不单独搜索词缀。"""
    x, y, w, h = cv2.boundingRect(mask)
    region = mask[y : y + h, x : x + w].astype(np.float32)
    region = cv2.resize(region, (48, 24), interpolation=cv2.INTER_AREA)
    region = cv2.GaussianBlur(region, (5, 5), 0.95)
    return (region / max(1e-6, np.linalg.norm(region))).ravel()


@lru_cache(maxsize=1)
def _dictionary(wide=False):
    fonts = Path("/System/Library/Fonts")
    faces = [
        (fonts / "STHeiti Medium.ttc", 1),
        (fonts / "STHeiti Light.ttc", 1),
        (fonts / "Supplemental/Arial Unicode.ttf", 0),
    ]
    ping = next(
        Path("/System/Library/AssetsV2/com_apple_MobileAsset_Font8").glob(
            "*/AssetData/PingFang.ttc"
        ),
        fonts / "PingFang.ttc",
    )
    faces.extend((ping, index) for index in (3, 11))
    if wide:
        faces = [(fonts / "Supplemental/Songti.ttc", i) for i in (0, 1, 3, 4, 6)]
        faces.extend((fonts / "Hiragino Sans GB.ttc", i) for i in (0, 2))
        assets = Path("/System/Library/AssetsV2/com_apple_MobileAsset_Font8")
        for name, ids in [("Kaiti.ttc", [0, 3, 5]), ("STFANGSO.ttf", [0])]:
            file = next(assets.glob("*/AssetData/" + name), None)
            if file:
                faces.extend((file, i) for i in ids)
    vectors = []
    for path, index in faces:
        if not path.is_file():
            continue
        for size in (12, 14, 16, 18, 21, 25, 30):
            try:
                font = ImageFont.truetype(str(path), size, index=index)
            except OSError:
                continue
            for word in _LEXICON:
                image = Image.new("L", (100, 64))
                ImageDraw.Draw(image).text((6, 6), word, 255, font=font)
                vectors.append(_feature(np.uint8(np.asarray(image) > 103)))
    if not vectors:
        raise RuntimeError("未找到可绘制中文字形的系统字体")
    return np.stack(vectors)


def _runs(mask):
    # 连通相邻字和笔画。保留整组包围框，避免把“开始游戏”识别成“开始”。
    blobs = cv2.dilate(mask, np.ones((5, 9), np.uint8))
    regions = cv2.connectedComponentsWithStats(blobs, connectivity=8)[2][1:]
    for x, y, w, h, area in regions:
        if h < 12 or h > 53 or area < 160 or not 1.24 < w / h < 3.0:
            continue
        part = mask[y : y + h, x : x + w]
        a, b, tw, th = cv2.boundingRect(part)
        if th < 9 or not 1.62 < tw / th < 2.58:
            continue
        group = part[b : b + th, a : a + tw]
        if not 0.13 < cv2.countNonZero(group) / (tw * th) < 0.78:
            continue
        yield group, (int(x + a + tw // 2), int(y + b + th // 2))


def _read(bgr):
    # 对深底白字、浅底深字使用对称的整屏搜索。剔除单色块和噪点。
    for lo, hi in ((158, 255), (0, 118)):
        mask = cv2.inRange(bgr, (lo,) * 3, (hi,) * 3)
        for group, point in _runs(mask):
            scores = np.einsum("if,f->i", _dictionary(), _feature(group))
            scores = scores.reshape(-1, len(_LEXICON)).max(axis=0)
            runner, best = np.argsort(scores)[-2:]
            if scores[best] < 0.74 or scores[best] - scores[runner] < 0.022:
                continue
            yield _LEXICON[best], point


def aim(bgr, goal):
    """只在目标可唯一确认时返回点击点或拖拽起终点，否则放弃本帧。"""
    matches = re.findall("|".join(WORDS[:-1]), goal)
    if len(matches) != 1:
        return None, None
    labels = list(_read(bgr))
    dests = [p for word, p in labels if word == matches[0]]
    ships = [p for word, p in labels if word == "飞船"]
    if len(dests) != 1 or len(ships) > 1 or ("飞船" in goal and not ships):
        return None, None
    return (ships[0], dests[0]) if ships else (dests[0], None)
