from common import *
import numpy as np
from PIL import ImageDraw, ImageFont
from mlx_vlm.models.qwen3_5.vision import VisionModel
from mlx_vlm.models.qwen3_5.config import VisionConfig

W, H = 448, 256
names = "开始 继续 确定 返回 取消 重试 设置 关闭 进入 恢复 Play Back OK Retry".split()


def tower():
    guard(True)
    conf = VisionConfig.from_dict(
        json.loads((MODEL / "config.json").read_text())["vision_config"]
    )
    model = VisionModel(conf)
    files = json.loads((MODEL / "model.safetensors.index.json").read_text())[
        "weight_map"
    ]
    weights = {}
    for file in sorted({v for k, v in files.items() if k.startswith("model.visual.")}):
        weights.update(
            {
                k[13:]: v
                for k, v in mx.load(str(MODEL / file)).items()
                if k.startswith("model.visual.")
            }
        )
    model.load_weights(list(model.sanitize(weights).items()), strict=True)
    model.freeze()
    model.eval()
    mx.eval(model.parameters())
    return model


def encode(model, im):
    x = np.asarray(im.convert("RGB").resize((W, H)), dtype=np.float32) / 127.5 - 1
    x = x.reshape(H // 32, 2, 16, W // 32, 2, 16, 3).transpose(0, 3, 1, 4, 6, 2, 5)
    x = np.repeat(x.reshape(-1, 3, 1, 16, 16), 2, axis=2).reshape(-1, 1536)
    z, _ = model(mx.array(x).astype(mx.bfloat16), mx.array([[1, H // 16, W // 16]]))
    mx.eval(z)
    return z.reshape(H // 32, W // 32, 4096)


def scene(seed):
    r = random.Random(seed)
    im = Image.new("RGB", (W, H), tuple(r.randrange(20, 160) for _ in range(3)))
    d = ImageDraw.Draw(im)
    for _ in range(16):
        x = r.randrange(W)
        y = r.randrange(H)
        a = r.randint(4, 70)
        d.ellipse(
            (x, y, x + a, y + a), fill=tuple(r.randrange(20, 155) for _ in range(3))
        )
    boxes = []
    n = r.randint(2, 5)
    for label in r.sample(names, n):
        for _ in range(120):
            w, h = r.randint(88, 135), r.randint(34, 54)
            x, y = r.randint(8, W - w - 8), r.randint(6, H - h - 6)
            if all(
                x > u + c + 4 or x + w < u - 4 or y > v + b + 4 or y + h < v - 4
                for _, u, v, c, b in boxes
            ):
                break
        else:
            continue
        boxes.append([label, x, y, w, h])
        bg = r.choice(
            [
                "#418dd6",
                "#4bad64",
                "#cd5650",
                "#a269c5",
                "#d88d29",
                "#464d5e",
                "#217664",
                "#e9edef",
            ]
        )
        d.rounded_rectangle(
            (x, y, x + w, y + h),
            radius=r.randrange(1, 16),
            fill=bg,
            outline="#192a36",
            width=2,
        )
        font = ImageFont.truetype(
            r.choice(
                [
                    "/System/Library/Fonts/STHeiti Medium.ttc",
                    "/System/Library/Fonts/STHeiti Light.ttc",
                    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
                ]
            ),
            r.randint(16, min(24, h - 8)),
        )
        a, b, c, e = d.textbbox((0, 0), label, font=font)
        d.text(
            (x + (w - c - a) / 2, y + (h - e - b) / 2),
            label,
            font=font,
            fill="black" if bg == "#e9edef" else "white",
            stroke_width=r.choice([0, 1]),
            stroke_fill="#26313e",
        )
    px, py = r.randrange(4, W - 15), r.randrange(3, H - 18)
    if r.random() < 0.25:
        _, x, y, w, h = r.choice(boxes)
        px = r.randrange(x + 4, x + w - 5)
        py = r.randrange(y + 4, y + h - 5)
    d.polygon(
        [(px, py), (px + 4, py + 14), (px + 7, py + 10), (px + 13, py + 7)],
        fill="white",
        outline="black",
        width=2,
    )
    return im, boxes, (px, py)
