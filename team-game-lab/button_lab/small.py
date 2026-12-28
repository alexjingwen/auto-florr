from vision import *


def small(seed, background=None, cursor=None):
    r = random.Random(seed)
    if background is None:
        im = Image.new(
            "RGB", (W * 3, H * 3), tuple(r.randrange(20, 170) for _ in range(3))
        )
        d = ImageDraw.Draw(im)
        for _ in range(70):
            x = r.randrange(W * 3)
            y = r.randrange(H * 3)
            a = r.randint(6, 140)
            d.ellipse(
                (x, y, x + a, y + a), fill=tuple(r.randrange(20, 155) for _ in range(3))
            )
    else:
        im = background.resize((W * 3, H * 3)).convert("RGB")
        d = ImageDraw.Draw(im)
        if r.random() < 0.8:
            w, h = r.randint(260, 1050), r.randint(150, 560)
            u, v = r.randrange(W * 3 - w), r.randrange(H * 3 - h)
            d.rounded_rectangle(
                (u, v, u + w, v + h),
                radius=15,
                fill=tuple(r.randint(38, 150) for _ in range(3)),
                outline="#283540",
                width=4,
            )
    boxes = []
    for n in r.sample(names, r.randint(1, 6)):
        for _ in range(150):
            w, h = r.randint(80, 185), r.randint(24, 62)
            x, y = r.randrange(9, W * 3 - w - 9), r.randrange(9, H * 3 - h - 9)
            if all(
                x > u + c + 30 or x + w < u - 30 or y > v + b + 30 or y + h < v - 30
                for _, u, v, c, b in boxes
            ):
                break
        else:
            continue
        boxes.append([n, x, y, w, h])
        bg = r.choice(
            [
                "#418dd6",
                "#4bad64",
                "#cd5650",
                "#a269c5",
                "#d88d29",
                "#464d5e",
                "#217664",
                "#45a7fa",
            ]
        )
        d.rounded_rectangle(
            (x, y, x + w, y + h),
            radius=r.randrange(1, 12),
            fill=bg,
            outline="#192a36",
            width=3,
        )
        font = ImageFont.truetype(
            r.choice(
                [
                    "/System/Library/Fonts/STHeiti Medium.ttc",
                    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
                ]
            ),
            r.randint(14, min(29, h - 6)),
        )
        a, b, c, e = d.textbbox((0, 0), n, font=font)
        d.text(
            (x + (w - c - a) / 2, y + (h - e - b) / 2),
            n,
            font=font,
            fill="white",
            stroke_width=r.choice([0, 1, 2]),
            stroke_fill="#26313e",
        )
    px, py = r.randrange(12, W * 3 - 20), r.randrange(10, H * 3 - 20)
    if r.random() < 0.35:
        _, x, y, w, h = r.choice(boxes)
        px = r.randrange(x - 15, x + w + 10)
        py = r.randrange(y - 8, y + h + 9)
    if cursor:
        arr = np.array(im)
        cursor(arr, (px, py))
        im = Image.fromarray(arr)
    else:
        for color, width in [("black", 5), ("white", 3)]:
            for a, b in [(5, 14), (13, 6), (15, 15)]:
                d.line((px, py, px + a, py + b), fill=color, width=width)
    return (
        im,
        [[n, x / 3, y / 3, w / 3, h / 3] for n, x, y, w, h in boxes],
        (px / 3, py / 3),
    )
