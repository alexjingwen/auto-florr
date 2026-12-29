"""Dense visual readout with no prompt positions, board state or target geometry."""

import hashlib
import json
import os
import sys
from pathlib import Path

import cv2
import numpy as np

home = Path(__file__).resolve().parent
lab = home.parent / "buttons28"
if not lab.exists():
    lab = home.parent / "button_lab"
sys.path[:0] = [str(lab), str(home.parent), str(Path.home() / ".dsh/team-game/app")]
import button_actor
import florr_actor
from vision import guard, monitor, mx, nn, root, tower

os.chdir(home)
W, H = 704, 448
GH, GW = H // 8, W // 8


def pixels(im):
    return cv2.resize(im, (W, H), interpolation=cv2.INTER_AREA)[:, :, ::-1].copy()


def encode(net, rgb):
    x = rgb.astype(np.float32) / 127.5 - 1
    x = x.reshape(H // 32, 2, 16, W // 32, 2, 16, 3).transpose(0, 3, 1, 4, 6, 2, 5)
    x = np.repeat(x.reshape(-1, 3, 1, 16, 16), 2, axis=2).reshape(-1, 1536)
    z, _ = net(mx.array(x).astype(mx.bfloat16), mx.array([[1, H // 16, W // 16]]))
    return z.reshape(H // 32, W // 32, 4096).astype(mx.float16)


def origin(net, marked):
    x, y, conf = button_actor.locate(net, marked)
    return x, y, conf


def cursor():
    m = button_actor.Cursor()
    local = home / "cursor.safetensors"
    m.load_weights(
        str(
            local
            if local.is_file()
            else root / "training/buttons226/cursor.safetensors"
        )
    )
    m.eval()
    return m


def florr_rows():
    records = []
    for f in (root / "training/actor-progress/florr").glob("*/sample.json"):
        d = json.loads(f.read_text())
        e = d.get("evidence", {})
        b = e.get("feedback", {})
        receipt = d.get("receipt")
        if (
            not isinstance(receipt, dict)
            or b.get("view") != "model_pointer"
            or not b.get("insideAfter")
        ):
            continue
        if e["kind"] not in ("transition", "pointer_entry"):
            continue
        if "当前指针" in d.get("prompt", ""):
            continue
        if not f.with_name("actor.png").exists():
            continue
        # The cursor in these full frames is already visible. Use relative action only.
        records.append(
            dict(
                game="florr",
                file=str(f.with_name("actor.png")),
                label=b["label"],
                stamp=d["time"],
                hit=True,
                cmd=dict(dx=receipt["dx"], dy=receipt["dy"], drag=None),
                event=e["kind"],
            )
        )
    return sorted(records, key=lambda r: r["stamp"])


def read(folder):
    f = Path(folder) / "scores.jsonl"
    if not f.exists():
        return []
    rows = []
    for line in f.read_text().splitlines():
        item = json.loads(line)
        rows.append(dict(item, file=str(Path(folder) / (item["key"] + ".png"))))
    return rows


def marked_frame(row, im):
    if row["game"] == "florr":
        return im
    result = im.copy()
    florr_actor.draw_cursor(result, (row["x"], row["y"]))
    return result


def cache_name(row):
    return Path("cache") / (
        hashlib.sha256(row["file"].encode()).hexdigest() + ".safetensors"
    )


def extract(folders):
    v = tower()
    c = cursor()
    count = 0
    Path("cache").mkdir(exist_ok=True, mode=0o700)
    records = florr_rows()
    Path("florr.json").write_text(json.dumps(records))
    if any(not read(folder) for folder in folders):
        raise RuntimeError("Collect all demonstration runs first")
    work = records + [
        r for folder in folders for r in read(folder) if r["hit"] or r.get("negative")
    ]
    for r in work:
        path = cache_name(r)
        if (
            path.exists()
            and path.stat().st_mtime_ns > Path(r["file"]).stat().st_mtime_ns
        ):
            continue
        if count % 8 == 0:
            guard()
        im = cv2.imread(r["file"])
        p = origin(c, marked_frame(r, im))
        z = encode(v, pixels(im))
        tmp = path.with_suffix(".tmp.safetensors")
        mx.save_safetensors(str(tmp), dict(z=z, p=mx.array(p)))
        tmp.replace(path)
        count += 1
        if count % 32 == 0:
            print(
                count,
                r["game"],
                round(mx.get_peak_memory() / 2**30, 2),
                monitor.gateway_load(),
                flush=True,
            )
    print("cached", count)


# The instruction selects semantics, never the location. The same tensor predicts all roles.
roles = ["目标", "飞船", "港口", "未翻开的格子", "开始", "继续", "确定"] + [
    c + p for c in "白黑" for p in "后车象马兵"
]


def goal(game):
    if game in ("star", "orchard", "target", "switch"):
        return "点击目标"
    if game in ("dock", "harbor"):
        return "拖动飞船到港口"
    if game == "mine":
        return "点击未翻开的格子"
    raise ValueError(game)


def queries(instruction):
    if "吃" in instruction:
        return [roles.index(k) for k in instruction.split("吃")]
    if instruction == "拖动飞船到港口":
        return [1, 2]
    return [roles.index(instruction.removeprefix("点击"))]


def task(row):
    if row["game"] == "chess":
        return row["goal"]
    if row["game"] == "florr":
        return "点击" + row["label"]
    return goal(row["game"])


class Link(nn.Module):
    def __init__(self):
        super().__init__()
        self.semantic = nn.Linear(4096, 48)
        self.detail = nn.Sequential(
            nn.Conv2d(3, 12, 5, 2, 2),
            nn.GELU(),
            nn.Conv2d(12, 24, 5, 2, 2),
            nn.GELU(),
            nn.Conv2d(24, 48, 5, 2, 2),
            nn.GELU(),
            nn.Conv2d(48, 48, 3, padding=1),
            nn.GELU(),
        )
        self.join = nn.Conv2d(96, 64, 3, padding=1)
        self.norm = nn.LayerNorm(64)
        self.project = nn.Conv2d(64, len(roles) + 2, 1)

    def __call__(self, rgb, z):
        visual = nn.gelu(self.semantic(mx.fast.rms_norm(z, None, 1e-5)))
        visual = mx.repeat(mx.repeat(visual, 4, axis=1), 4, axis=2)
        pixels = self.detail(rgb.astype(mx.float32) / 127.5 - 1)
        y = self.join(mx.concatenate((visual, pixels), axis=-1))
        y = self.project(nn.gelu(self.norm(y))).reshape(len(rgb), GH * GW, -1)
        return y[:, :, :-2], mx.tanh(y[:, :, -2:]) * 0.6


def loss(model, rgb, z, channel, idx, offset, mask):
    scores, delta = model(rgb, z)
    rows = mx.arange(len(z))[:, None]
    logits = scores.transpose(0, 2, 1)[rows, channel]
    logits = mx.pad(logits, [(0, 0), (0, 0), (0, 1)], constant_values=7.0)
    ce = (
        mx.logsumexp(logits, axis=-1)
        - mx.take_along_axis(logits, idx[..., None], axis=-1)[..., 0]
    )
    dist = mx.sum((delta[rows, mx.minimum(idx, GH * GW - 1)] - offset) ** 2, axis=-1)
    return mx.sum((ce + dist * (idx < GH * GW)) * mask) / mx.sum(mask)


def decode(scores, delta, channels, w, h):
    result = []
    for c in channels:
        s = scores[:, c]
        i = int(s.argmax())
        a, b = divmod(i, GW)
        x, y = delta[i]
        result.append(
            (float((b + 0.5 + x) * w / GW), float((a + 0.5 + y) * h / GH), float(s[i]))
        )
    return result


class Actor:
    def __init__(self, path, menu_path=None):
        self.v = tower()
        self.c = cursor()
        self.m = Link()
        self.m.load_weights(path)
        self.m.eval()
        self.menu = None
        if menu_path:
            from menu_gate import MenuGate

            self.menu = MenuGate()
            self.menu.load_weights(str(menu_path))
            self.menu.eval()
        self.n = 0

    def __call__(self, im, marked, text):
        try:
            channels = queries(text)
        except ValueError:
            return dict(act=False)
        if len(channels) not in (1, 2):
            return dict(act=False)
        if self.n % 8 == 0:
            guard()
        self.n += 1
        h, w = im.shape[:2]
        rgb = pixels(im)
        z = encode(self.v, rgb)
        if self.menu is not None and not self.menu.allows(z, text):
            return dict(act=False)
        scores, delta = self.m(mx.array(rgb)[None], z[None])
        points = decode(np.asarray(scores[0]), np.asarray(delta[0]), channels, w, h)
        u, v, certainty = origin(self.c, marked)
        if any(s < 7 for x, y, s in points) or not np.isfinite(u + v):
            return dict(act=False)
        x, y, _ = points[0]
        drag = None
        if len(points) == 2:
            drag = [round(points[1][0] - x), round(points[1][1] - y)]
        return dict(act=True, dx=round(x - u), dy=round(y - v), drag=drag)


if __name__ == "__main__":
    extract(["train", "chess_full", "blank"])
