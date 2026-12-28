from clicks import *
from mixed import source
from cursor_net import Cursor, locate
import cv2, florr_actor
from small import small


def full(seed, paths):
    with Image.open(random.Random(seed).choice(paths)) as bg:
        im, boxes, p = small(seed, bg, florr_actor.draw_cursor)
    return im, boxes, p


def measure(net, image):
    im = np.asarray(image.convert("RGB"))
    x, y, conf = locate(net, cv2.cvtColor(im, cv2.COLOR_RGB2BGR))
    return x * W / image.width, y * H / image.height, conf


def experiment(encoder, net, model, items):
    rows = []
    results = []
    metrics = []
    for i, (im, boxes, p) in enumerate(items):
        if i % 8 == 0:
            guard()
        z = encode(encoder, im)[None]
        raw = next(decode(model, z))
        cursor = measure(net, im)
        metrics.append(
            [
                np.hypot(raw[-1][0] - p[0], raw[-1][1] - p[1]),
                np.hypot(cursor[0] - p[0], cursor[1] - p[1]),
            ]
        )
        row = []
        for n in names:
            tx, ty, _ = raw[names.index(n)]
            present = any(m == n for m, *_ in boxes)
            hit = []
            for px, py, _ in [raw[-1], cursor]:
                u = p[0] + round(tx - px)
                v = p[1] + round(ty - py)
                selected = [
                    m for m, x, y, w, h in boxes if x <= u < x + w and y <= v < y + h
                ]
                hit.append([n in selected, present, bool(selected)])
            row.append(hit)
        rows.append(np.asarray(features(model, z))[0])
        results.append(row)
    return np.array(rows), np.array(results), np.array(metrics)


def train_gate(x, t):
    mx.random.seed(11)
    gate = gate_model()
    x = mx.array(x)
    y = mx.array(t[:, :, 1, 0].astype(np.float32))
    opt = AdamW(0.015)

    def loss_fn(g):
        s = g(x).squeeze(-1)
        return mx.mean(mx.logaddexp(s, 0) - s * y)

    fn = nn.value_and_grad(gate, loss_fn)
    for i in range(300):
        if i % 50 == 0:
            guard()
        loss, g = fn(gate)
        opt.update(gate, g)
        mx.eval(gate.parameters(), opt.state)
    gate.save_weights("click_refined.safetensors")
    return gate


def evaluate_cases(name, old, new, data):
    x, t, e = data
    print(name, len(x), "mean errors", e.mean(0), "median", np.median(e, axis=0))
    for mode, g, c in [("baseline", old, 0), ("cursor", old, 1), ("refined", new, 1)]:
        click = np.asarray(mx.sigmoid(g(mx.array(x))).squeeze(-1)) >= 0.85
        good, present, landed = t[:, :, c, :].transpose(2, 0, 1)
        print(
            mode,
            "raw",
            good.sum(),
            "hit",
            (good & click).sum(),
            "/",
            present.sum(),
            "miss",
            (present & ~good & click).sum(),
            "wrong",
            (present & ~good & click & landed).sum(),
            "false",
            int((click & ~present).sum()) if name == "synthetic" else "-",
        )


if __name__ == "__main__":
    from menu_replay import frames

    bg, samples = source()
    keys = json.loads(Path("backgrounds.json").read_text())
    train_paths = [bg[k][1] for k in keys[24:] if k in bg]
    test_paths = [bg[k][1] for k in keys[:24] if k in bg]
    model = Ground()
    model.load_weights("head226.safetensors")
    old = gate_model()
    old.load_weights("click226.safetensors")
    net = Cursor()
    net.load_weights("cursor.safetensors")
    encoder = tower()
    recent = json.loads(Path("recent.json").read_text())
    real = [(im, *truth) for im, truth in frames()]
    for path, t in samples.values():
        if t in recent:
            with Image.open(path) as im:
                real.append((im.copy(), *t))

    def batch(paths, start, count):
        return experiment(
            encoder, net, model, (full(start + i, paths) for i in range(count))
        )

    print("training")
    x, t, _ = batch(train_paths, 392001, 384)
    new = train_gate(x, t)
    evaluate_cases("replay", old, new, experiment(encoder, net, model, real))
    evaluate_cases("synthetic", old, new, batch(test_paths, 492001, 128))
