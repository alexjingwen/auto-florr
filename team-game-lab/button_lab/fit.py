from head import *
from mlx.optimizers import AdamW

guard(True)


def read(i):
    f = Path("batch%02d.safetensors" % i)

    z = mx.load(str(f))["z"]
    labels = json.load(f.with_suffix(".json").open())
    return z, labels, *targets(labels)


def fit(count, epochs):
    mx.random.seed(28)
    model = Ground()
    opt = AdamW(0.001, weight_decay=0.01)
    fn = nn.value_and_grad(model, loss)
    rng = random.Random(8)
    if count in (82, 178, 226):
        batches = [
            read(i)
            for i in [
                *range(46),
                *range(50, 78),
                *range(82, count),
                46,
                47,
                78,
                79,
                48,
                49,
                80,
                81,
            ]
        ]
    else:
        batches = [read(i) for i in range(count)]
    n = 4 if count in (82, 178, 226) else 2
    best = -1e9
    for e in range(epochs):
        guard()
        train = batches[: -2 * n]
        rng.shuffle(train)
        opt.learning_rate = 0.001 if e < epochs * 0.6 else 0.0003
        for step, (z, _, y, d) in enumerate(train):
            if step and step % 64 == 0:
                guard()
            v, g = fn(model, z, y, d)
            opt.update(model, g)
            mx.eval(model.parameters(), opt.state, v)
        stats = evaluate(model, batches[-2 * n : -n])
        score = stats["hits"] - 2 * stats["other"] - stats["false"]
        print(
            count,
            e + 1,
            round(v.item(), 4),
            stats,
            round(mx.get_peak_memory() / 2**30, 2),
        )
        if score > best:
            model.save_weights("head%d.safetensors" % count)
            best = score
    model.load_weights("head%d.safetensors" % count)
    for cutoff in [0.25, 0.5, 0.75, 0.9]:
        for i in range(-n, 0, 2):
            print("holdout", count, i, cutoff, evaluate(model, batches[i:][:2], cutoff))


if __name__ == "__main__":
    for count in map(int, sys.argv[1:] or [50, 82]):
        fit(count, {16: 12, 50: 24, 82: 32, 178: 32, 226: 32}[count])
