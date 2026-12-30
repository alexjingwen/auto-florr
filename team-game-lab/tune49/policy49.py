"""Region and gesture heads for a shared, frozen Lumine2 visual tower."""

import json
from pathlib import Path
import numpy as np
import mlx.core as mx
import mlx.nn as nn
from vision49 import describe, encode


class Matcher(nn.Module):
    def __init__(self, width, n):
        super().__init__()
        self.conv = nn.Sequential(
            nn.Conv2d(3, 16, 3, 2, 1),
            nn.GELU(),
            nn.Conv2d(16, 24, 3, 2, 1),
            nn.GELU(),
            nn.Conv2d(24, 32, 3, 2, 1),
            nn.GELU(),
        )
        self.img = nn.Linear(288, 80)
        self.structure = nn.Linear(width, 80)
        self.norm = nn.LayerNorm(80)
        self.out = nn.Linear(80, n)
        self.side = nn.Sequential(nn.Linear(width, 96), nn.GELU(), nn.Linear(96, n))
        self.null = mx.zeros((n,))

    def __call__(self, rgb, attr):
        x = self.conv(rgb.astype(mx.float32) / 127.5 - 1.0).reshape(-1, 288)
        z = self.img(x) + self.structure(attr) * 2.5
        return self.out(self.norm(nn.gelu(z))) + self.side(attr * 2.0)


class Motion(nn.Module):
    def __init__(self, n):
        super().__init__()
        self.layers = nn.Sequential(nn.Linear(4, 24), nn.GELU(), nn.Linear(24, n))

    def __call__(self, x):
        return self.layers(x)


def movement_input(distance, source, dest, single):
    return [np.log1p(distance), float(source), float(dest), float(single)]


def load_model(folder, epoch):
    meta = json.loads((folder / "model.json").read_text())
    net = Matcher(meta["width"], len(meta["labels"]))
    net.load_weights(str(folder / f"match-{epoch}.safetensors"))
    gate = Motion(len(meta["keys"]))
    gate.load_weights(str(folder / "motion.safetensors"))
    net.eval()
    gate.eval()
    return net, gate, meta


def locate(net, meta, xyz, rgb, attr):
    values = np.asarray(net(mx.array(rgb), mx.array(attr)))
    scores = np.vstack([np.asarray(net.null)[None], values])
    return {
        name: None if i == 0 else xyz[i - 1].tolist()
        for name, i in zip(meta["labels"], scores.argmax(0))
    }


def act(gate, meta, points, start, source, dest):
    src = points.get(source)
    goal = points.get(dest)
    d = np.linalg.norm(np.array(src) - start) if src else 0.0
    z = movement_input(d, src is not None, goal is not None, source == dest)
    a = int(mx.argmax(gate(mx.array([z], mx.float32)), axis=1).item())
    op = meta["keys"][a]
    end = {"origin": start, "source": src, "destination": goal}[op["endpoint"]]
    if end is None:
        raise ValueError("Unresolved motion endpoint")
    dx, dy = (np.rint(np.array(end) - start).astype(int)).tolist()
    return dict(dx=dx, dy=dy, keys=op["keys"], wheel=0)


class DragPolicy:
    def __init__(
        self, vision, folder, epoch, layout=None, strength=72.0, adaptive=False
    ):
        from geometry49 import Prior

        self.prior = Prior(layout) if layout else None
        self.strength = strength
        self.adaptive = adaptive
        self.vision = vision
        self.net, self.gate, self.meta = load_model(Path(folder), epoch)

    def infer(self, image, start, source, dest):
        from geometry49 import fused

        heat = encode(self.vision, image)
        if self.adaptive:
            from geometry49 import ensemble
            from vision49 import regions

            boxes = regions(image)
            feat = describe(image, heat, 0.16, boxes)
            alt = describe(image, heat, 0.30, boxes)[2]
            pts = ensemble(self.net, self.meta, self.prior, feat, alt, self.strength)
            return act(self.gate, self.meta, pts, start, source, dest)
        features = describe(image, heat)
        pts = (
            locate(self.net, self.meta, *features)
            if self.prior is None
            else fused(self.net, self.meta, self.prior, *features, self.strength)
        )
        return act(self.gate, self.meta, pts, start, source, dest)
