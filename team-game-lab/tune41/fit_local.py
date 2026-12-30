"""Learn from successful cross-game clicks. No validation frames are used for gradient updates."""

from pathlib import Path
import json, sys, random, collections
from mlx.optimizers import AdamW

ROOT = Path(__file__).resolve().parent
LAB = ROOT.parent
sys.path.insert(
    0, str(LAB if (LAB / "button_actor.py").exists() else LAB.parent / "AutoPlay")
)
from localize41 import Refiner, patch, SIDE, cv2, mx, nn, np
from compact_act_server import check_memory

VISUAL = LAB / ("link29" if (LAB / "link29").exists() else "visual_actions")
WORDS = LAB / ("link32" if (LAB / "link32").exists() else "word_lab")
import word_actor


def dataset():
    reader = word_actor.load(
        Path.home() / ".dsh/team-game/training/policy38/glyph32.safetensors",
        expanded=True,
        wide=True,
    )
    records = json.loads((VISUAL / "florr.json").read_text())
    cutoff = records[-24]["stamp"]
    for r in records:
        if r["stamp"] >= cutoff:
            continue
        im = cv2.imread(r["file"])
        conf, x, y = word_actor.locate(reader, im, [r["label"]])[r["label"]]
        if conf:
            yield "train", "florr", im, x, y
    for group in ("batch1", "batch2", "batch3", "batch4"):
        folder = WORDS / group
        keep = collections.Counter()
        for row in map(json.loads, (folder / "scores.jsonl").read_text().splitlines()):
            if not row["hit"] or row["negative"]:
                continue
            game = row["game"]
            if keep[game] >= 90:
                continue
            keep[game] += 1
            im = cv2.imread(str(folder / (row["key"] + ".png")))
            yield (
                ("dev" if group == "batch4" else "train"),
                game,
                im,
                row["x"] + row["cmd"]["dx"],
                row["y"] + row["cmd"]["dy"],
            )


def data():
    rng = random.Random(410)
    examples = {"train": [], "dev": []}
    counts = collections.Counter()
    for i, (split, g, im, x, y) in enumerate(dataset()):
        if i % 50 == 0:
            check_memory()
        counts[split, g] += 1
        for _ in range(10):
            a, b = rng.uniform(-21, 21), rng.uniform(-21, 21)
            examples[split].append((patch(im, x - a, y - b), [a / SIDE, b / SIDE]))
    print("source examples", counts, flush=True)
    return [
        [mx.array(np.stack(v)) for v in zip(*examples[split])]
        for split in ("train", "dev")
    ]


def train():
    check_memory(loading=True)
    mx.set_cache_limit(120 * 2**20)
    mx.random.seed(410)
    (x, y), (test, truth) = data()
    print("patches", len(x), len(test))
    net = Refiner()
    opt = AdamW(0.001, weight_decay=0.01)

    def loss(model, im, label):
        return mx.sqrt(mx.sum((model(im) - label) ** 2, axis=1) + 1e-5).mean()

    step = nn.value_and_grad(net, loss)
    best = float("inf")
    for epoch in range(20):
        check_memory()
        if epoch == 14:
            opt.learning_rate = 0.00025
        idx = mx.random.permutation(len(x))
        for i in range(0, len(idx), 96):
            ids = idx[i : i + 96]
            cost, grad = step(net, x[ids], y[ids])
            opt.update(net, grad)
            mx.eval(net.parameters(), opt.state)
        err = np.concatenate(
            [
                np.linalg.norm(
                    np.asarray(net(test[j : j + 96]) - truth[j : j + 96]), axis=1
                )
                * SIDE
                for j in range(0, len(test), 96)
            ]
        )
        score = err.mean()
        print(
            epoch + 1,
            score,
            np.percentile(err, [50, 95]),
            round(mx.get_peak_memory() / 2**30, 3),
            flush=True,
        )
        if score < best:
            net.save_weights(str(ROOT / "local.safetensors"))
            best = score


if __name__ == "__main__":
    train()
