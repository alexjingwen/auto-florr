import sys
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent / "button_lab"))
from mixed import source, small, florr_actor, Image, random, json, guard, names
from menu_replay import frames

(here / "frames").mkdir(exist_ok=True)
bg, samples = source()
items = [(im.filename, t) for im, t in frames()]
recent = json.loads(Path("recent.json").read_text())
for t in recent:
    items.append((str(next(f for f, row in samples.values() if row == t)), t))
used = {str(f) for f, t in items}
extra = []
for f, t in samples.values():
    if str(f) in used:
        continue
    r = json.loads(f.with_name("sample.json").read_text())
    fb = r["evidence"]["feedback"]
    if not fb.get("insideAfter"):
        continue
    a = r["receipt"]
    key = any(a["keys"])
    if key and r["evidence"].get("kind") != "transition":
        continue
    extra.append(
        dict(
            frame=str(f),
            game="menu",
            split="train",
            kind="real_click" if key else "real_move",
            goal=f"点击「{fb['label']}」按钮。",
            dx=a["dx"],
            dy=a["dy"],
            click=key,
        )
    )
(here / "extra.json").write_text(json.dumps(extra, ensure_ascii=False))
(here / "real.json").write_text(json.dumps(items, ensure_ascii=False))
keys = json.loads(Path("backgrounds.json").read_text())
train = [bg[k][1] for k in keys[24:] if k in bg]
valid = [bg[k][1] for k in keys[:24] if k in bg]
rows = []


def packet(dx, dy, click):
    return (
        "<|action_start|>"
        + "<|action_sep|>".join(
            [f"{dx} {dy} 0", *(["LB", "LB"] + [""] * 4 if click else [""] * 6)]
        )
        + "<|action_end|>"
    )


for i in range(432):
    if i % 24 == 0:
        guard()
    split = "train" if i < 384 else "valid"
    rng = random.Random(926801 + i)
    with Image.open(rng.choice(train if split == "train" else valid)) as src:
        im, boxes, _ = small(926801 + i, src, lambda a, p: None)
    label, x, y, w, h = rng.choice(boxes)
    x, y, w, h = [round(c * 3) for c in (x, y, w, h)]
    cx, cy = x + w // 2, y + h // 2
    mode = i % 8
    if mode in (0, 1, 2):
        px, py = rng.randint(x + 3, x + w - 4), rng.randint(y + 3, y + h - 4)
        kind = "inside"
        dx = dy = 0
        click = True
    elif mode == 3:
        label = rng.choice([n for n in names if not any(n == b[0] for b in boxes)])
        px, py = rng.randrange(12, 1320), rng.randrange(10, 745)
        kind = "absent"
        dx = dy = 0
        click = False
    else:
        while True:
            px = cx + rng.randrange(-130, 131, 5)
            py = cy + rng.randrange(-100, 101, 5)
            if (
                8 < px < 1325
                and 8 < py < 746
                and not (x <= px < x + w and y <= py < y + h)
            ):
                break
        kind = "outside"
        dx, dy = cx - px, cy - py
        click = False
    import numpy as np

    a = np.array(im)
    florr_actor.draw_cursor(a, (px, py))
    f = here / "frames" / f"{i}.png"
    Image.fromarray(a).save(f, compress_level=1)
    rows.append(
        dict(
            id=i,
            frame=str(f),
            game="menu",
            split=split,
            kind=kind,
            goal=f"点击「{label}」按钮。",
            action=packet(dx, dy, click),
            truth=[x, y, w, h, px, py],
        )
    )
    if i % 32 == 31:
        print(len(rows))
(here / "full.json").write_text(json.dumps(rows, ensure_ascii=False))
