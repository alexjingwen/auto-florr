"""Learn whether the relative pointer action should include a click."""

from fit import read, AdamW
from head import *


def features(model, z):
    scores, _ = model(z)
    p = np.asarray(mx.sigmoid(scores).astype(mx.float32))
    flat = p.reshape(len(p), -1, len(names) + 1)
    best = np.sort(flat, axis=1)[:, -2:]
    rival = np.zeros_like(best[:, 1, :-1])
    for j in range(len(names)):
        cells = flat[:, :, j].argmax(axis=1)
        rival[:, j] = np.delete(flat[np.arange(len(p)), cells, :-1], j, axis=1).max(
            axis=1
        )
    cursor = np.broadcast_to(best[:, :, -1, None], (len(p), 2, len(names)))
    return mx.array(
        np.stack(
            [*best.transpose(1, 0, 2)[:, :, :-1], *cursor.transpose(1, 0, 2), rival],
            axis=-1,
        )
    )


def relative(points, label):
    tx, ty, _ = points[names.index(label)]
    px, py, _ = points[-1]
    return round(tx - px), round(ty - py)


def action(model, gate, z, label):
    if label not in names:
        return None
    if mx.sigmoid(gate(features(model, z)))[0, names.index(label), 0].item() < 0.85:
        return None
    dx, dy = relative(next(decode(model, z)), label)
    return dict(dx=dx, dy=dy, wheel=0, keys=[["LB"], [], [], [], [], []])


def grade(model, z, labels):
    rows = []
    for points, (boxes, (x, y)) in zip(decode(model, z), labels):
        row = []
        for n in names:
            dx, dy = relative(points, n)
            match = [
                m
                for m, u, v, w, h in boxes
                if u <= x + dx < u + w and v <= y + dy < v + h
            ]
            row.append((n in match, any(m == n for m, *_ in boxes), bool(match)))
        rows.append(row)
    return np.array(rows)


def dataset(model, parts):
    rows = []
    targets = []
    for i in parts:
        z, labels, *_ = read(i)
        rows.append(features(model, z))
        targets.append(grade(model, z, labels))
    return mx.concatenate(rows), np.concatenate(targets)


def gate_model():
    return nn.Sequential(nn.Linear(5, 24), nn.ReLU(), nn.Linear(24, 1))


def train(model, output="click.safetensors"):
    mx.random.seed(11)
    gate = gate_model()
    x, t = dataset(model, [46, 47, 78, 79])
    y = mx.array(t[:, :, 0].astype(np.float32))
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
    gate.save_weights(output)
    return gate


def report(gate, x, t):
    click = np.asarray(mx.sigmoid(gate(x)).squeeze(-1)) >= 0.85
    good, present, landed = t.transpose(2, 0, 1)
    for name, v in dict(
        requests=present,
        hits=click & good,
        miss=click & present & ~good,
        wrong=click & present & ~good & landed,
        absent=~present,
        false=click & ~present,
    ).items():
        print(name, int(v.sum()), end=" ")
    print()


if __name__ == "__main__":
    model = Ground()
    model.load_weights("head82.safetensors")
    gate = train(model)
    for parts in ([48, 49], [80, 81]):
        report(gate, *dataset(model, parts))
    if Path("real.json").exists():
        z = mx.load("real.safetensors")["z"]
        t = grade(model, z, json.loads(Path("real.json").read_text()))
        print(
            "real known targets only",
            int(
                (
                    t[:, :, 0]
                    & (
                        np.asarray(mx.sigmoid(gate(features(model, z))).squeeze(-1))
                        >= 0.85
                    )
                ).sum()
            ),
            len(t),
        )
