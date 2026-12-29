"""Collection only. Compare the requested word to visual runs from the full frame."""

from functools import lru_cache
from pathlib import Path
import cv2, numpy as np
from PIL import Image, ImageDraw, ImageFont
from word_actor import proposals
from labels import BUTTONS


def features(pixels):
    x = cv2.resize(pixels, (40, 20), interpolation=cv2.INTER_AREA).astype(np.float32)
    x = cv2.GaussianBlur(x, (5, 5), 0.85)
    x -= x.mean() * 0.5
    return (x / max(1e-7, np.linalg.norm(x))).ravel()


@lru_cache(maxsize=1)
def templates(variant=""):
    fonts = Path("/System/Library/Fonts")
    assets = Path("/System/Library/AssetsV2/com_apple_MobileAsset_Font8")
    faces = [
        (fonts / "STHeiti Medium.ttc", 1),
        (fonts / "STHeiti Light.ttc", 1),
        (fonts / "Supplemental/Arial Unicode.ttf", 0),
    ]
    faces.extend((fonts / "Supplemental/Songti.ttc", i) for i in [1, 3, 6])
    for name, ids in [("PingFang.ttc", [3, 11]), ("Kaiti.ttc", [0, 3])]:
        path = next(assets.glob("*/AssetData/" + name), fonts / name)
        if path.exists():
            faces.extend((path, i) for i in ids)
    if variant == "varied":
        faces = []
        for name, ids in [
            ("Yuanti", [0, 2, 4]),
            ("SimSong", [0, 1]),
            ("Hannotate", [0, 2]),
            ("Hanzipen", [0, 2]),
            ("Libian", [0]),
        ]:
            file = next(assets.glob("*/AssetData/" + name + ".ttc"), None)
            if file:
                faces.extend((file, i) for i in ids)
    if variant == "thin":
        faces = [(fonts / "Hiragino Sans GB.ttc", i) for i in [0, 2]]
        faces.append((fonts / "Supplemental/Songti.ttc", 4))
        face = next(assets.glob("*/AssetData/STFANGSO.ttf"), None)
        if face:
            faces.append((face, 0))
    out = []
    for file, i in faces:
        if not file.exists():
            continue
        for size in (13, 15, 17, 19, 21, 25, 29):
            font = ImageFont.truetype(str(file), size, index=i)
            for word in BUTTONS:
                im = Image.new("L", (90, 60))
                ImageDraw.Draw(im).text((3, 3), word, 255, font=font)
                mask = np.uint8(np.asarray(im) > 104) * 255
                x, y, w, h = cv2.boundingRect(mask)
                out.append(features(mask[y : y + h, x : x + w]))
    return np.stack(out)


def aim(im, goal, variant=""):
    found = []
    idx = BUTTONS.index(goal)
    for tile, (x, y, h) in proposals(im, whole=bool(variant)):
        v = features(tile[:, :, 0])
        score = (
            np.einsum("ij,j->i", templates(variant), v).reshape(-1, len(BUTTONS)).max(0)
        )
        if np.argmax(score) == idx and score[idx] > 0.67:
            found.append((float(score[idx]), round(x), round(y)))
    found.sort(reverse=True)
    if not found or (len(found) > 1 and found[0][0] - found[1][0] < 0.012):
        return None
    return found[0][1:]
