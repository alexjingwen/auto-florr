from vision import *


class Ground(nn.Module):
    def __init__(self):
        super().__init__()
        self.inp = nn.Linear(4096, 128)
        self.ctx = nn.Conv2d(128, 128, 3, padding=1)
        self.norm = nn.LayerNorm(128)
        self.out = nn.Linear(128, len(names) + 5)

    def __call__(self, z):
        a = nn.gelu(self.inp(mx.fast.rms_norm(z, None, 1e-5)))
        o = self.out(nn.gelu(self.norm(self.ctx(a) + a)))
        return o[..., : len(names) + 1], mx.tanh(o[..., len(names) + 1 :]) * 0.75


def targets(labels):
    out = np.zeros((len(labels), 8, 14, len(names) + 1), np.float32)
    offsets = np.zeros((len(labels), 8, 14, 4), np.float32)
    for i, (rects, p) in enumerate(labels):
        for c, x, y in [
            (names.index(n), x + w / 2, y + h / 2) for n, x, y, w, h in rects
        ] + [(len(names), *p)]:
            k = 0 if c < len(names) else 2
            j, l = int(y // 32), int(x // 32)
            out[i, j, l, c] = 1
            offsets[i, j, l, k : k + 2] = [x / 32 - l - 0.5, y / 32 - j - 0.5]
    return mx.array(out), mx.array(offsets)


def loss(model, z, y, d):
    scores, offset = model(z)
    p = mx.sigmoid(scores)
    bce = mx.logaddexp(0, scores) - scores * y
    cls = mx.sum(bce * mx.square(p - y) * (1 + 3 * y)) / mx.sum(y)
    mask = mx.stack([mx.max(y[..., :-1], axis=-1), y[..., -1]], axis=-1)
    reg = mx.sum(mx.square(offset - d) * mx.repeat(mask, 2, axis=-1)) / mx.sum(y)
    return cls + 2 * reg


def decode(model, z):
    s, d = model(z)
    prob = np.asarray(mx.sigmoid(s).astype(mx.float32))
    off = np.asarray(d.astype(mx.float32))
    for a, b in zip(prob, off):
        points = []
        for c in range(len(names) + 1):
            row, col = np.unravel_index(a[:, :, c].argmax(), (8, 14))
            ix = 0 if c < len(names) else 2
            ux, uy = b[row, col, ix : ix + 2]
            points.append(
                (
                    float((col + 0.5 + ux) * 32),
                    float((row + 0.5 + uy) * 32),
                    float(a[row, col, c]),
                )
            )
        yield points


def evaluate(model, batches, threshold=0.5):
    totals = Counter(hits=0, other=0, clicks=0)
    for z, labels, _, _ in batches:
        for ps, (rects, pt) in zip(decode(model, z), labels):
            px, py, pconf = ps[-1]
            totals["screens"] += 1
            totals["cursor_pixels"] += round(np.hypot(px - pt[0], py - pt[1]), 2)
            for name, x, y, w, h in rects:
                tx, ty, tc = ps[names.index(name)]
                totals["requests"] += 1
                totals["localized"] += int(x <= tx < x + w and y <= ty < y + h)
                ex, ey = pt[0] + round(tx - px), pt[1] + round(ty - py)
                hit = x <= ex < x + w and y <= ey < y + h
                totals["raw_hits"] += int(hit)
                if min(tc, pconf) < threshold:
                    continue
                totals["clicks"] += 1
                totals["hits"] += int(hit)
                totals["other"] += int(
                    any(
                        u <= ex < u + a and v <= ey < v + b and n != name
                        for n, u, v, a, b in rects
                    )
                )
            for j, name in enumerate(names):
                if not any(n == name for n, *_ in rects):
                    totals["absent"] += 1
                    totals["false"] += int(min(ps[j][2], pconf) >= threshold)
    return dict(totals)
