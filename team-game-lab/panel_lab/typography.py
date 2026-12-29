"""独立的事后字形诊断。只渲染单词，不读取实际关卡和答案框。"""

from collections import Counter
from pathlib import Path
import sys
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from env30 import guard
from labels import BUTTONS
import word_actor


def analyze(model, face, index):
    assets = Path("/System/Library/AssetsV2/com_apple_MobileAsset_Font8")
    path = next(assets.glob("*/AssetData/" + face + ".ttc"))
    totals = Counter()
    for size in range(14, 31):
        font = ImageFont.truetype(str(path), size, index=index)
        for word in BUTTONS:
            img = Image.new("L", (128, 72))
            ImageDraw.Draw(img).text((12, 8), word, 255, font=font)
            gray = np.asarray(img)
            for view in (gray, 255 - gray):
                bgr = cv2.cvtColor(view, cv2.COLOR_GRAY2BGR)
                totals["total"] += 1
                mask = gray >= (99 if view is not gray else 155)
                _, _, w, h = cv2.boundingRect(mask.astype(np.uint8))
                if h < 8:
                    totals["short"] += 1
                elif w > 2.64 * h:
                    totals["wide"] += 1
                if list(word_actor.proposals(bgr, whole=True, wide=model.wide)):
                    totals["proposed"] += 1
                    if word_actor.locate(model, bgr, [word])[word][0] >= 0.995:
                        totals["recognized"] += 1
    print(face, index, dict(totals))


if __name__ == "__main__":
    guard(True)
    model = word_actor.load(sys.argv[1], expanded=True, wide="--wide" in sys.argv)
    for face, index in [
        ("PingFang", 3),
        ("Yuanti", 0),
        ("SimSong", 0),
        ("Lantinghei", 0),
        ("Lantinghei", 1),
        ("Baoli", 0),
    ]:
        guard()
        analyze(model, face, index)
