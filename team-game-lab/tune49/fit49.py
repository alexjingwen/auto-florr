import os
import json
import numpy as np
from records49 import read, T, root
from policy49 import Matcher, Motion, mx, nn, movement_input
from mlx.optimizers import AdamW


def pilot_receipts():
    batch = T / "paired"
    success = {
        e["i"]
        for e in read(batch / "events.jsonl")
        if e["events"] == ["pointerdown"] + ["pointermove"] * 6 + ["pointerup"]
        and (
            e["after"].get("status") == "success"
            or int(e["after"].get("score", 0)) > int(e["before"].get("score", 0))
        )
    }
    for r in read(batch / "steps.jsonl"):
        if r["i"] not in success:
            continue
        c = r["cmd"]
        yield dict(
            game="pilot",
            evidence=["approach", "gain"][r["step"]],
            target=dict(mouse=c, keys_33ms=c["keys"]),
        )


def motion(rng, out, extend=False):
    rows = read(root / "tune47/full_fit.jsonl")
    if extend:
        rows += list(pilot_receipts())
    vocab = []
    x = []
    y = []
    for r in rows:
        kind = r["evidence"]
        if not (
            r["game"] in ("dock", "pilot")
            and kind in ("approach", "gain")
            or kind in ("wait", "score")
        ):
            continue
        a = r["target"]
        dest = {
            "approach": "source",
            "gain": "destination",
            "wait": "origin",
            "score": "source",
        }[kind]
        key = dict(endpoint=dest, keys=a["keys_33ms"])
        if key not in vocab:
            vocab.append(key)
        for _ in range(24):
            d = (
                np.hypot(a["mouse"]["dx"], a["mouse"]["dy"])
                if kind == "approach"
                else rng.uniform(0, 4)
            )
            both = (
                (1, 1) if kind != "wait" else [(0, 0), (0, 1), (1, 0)][rng.integers(3)]
            )
            if kind == "wait" and both[0]:
                d = rng.uniform(0, 900)
            if kind == "score":
                d = np.hypot(a["mouse"]["dx"], a["mouse"]["dy"])
            x.append(
                movement_input(
                    d, *both, kind == "score" or (kind == "wait" and rng.random() < 0.5)
                )
            )
            y.append(vocab.index(key))
    print(len(vocab), len(x), vocab)
    x, y = mx.array(np.array(x, "f")), mx.array(y)
    gate = Motion(len(vocab))
    opt = AdamW(0.03)
    step = nn.value_and_grad(
        gate, lambda m: nn.losses.cross_entropy(m(x), y, reduction="mean")
    )
    for i in range(180):
        loss, g = step(gate)
        opt.update(gate, g)
        mx.eval(gate.parameters(), opt.state, loss)
    print("motion", loss.item())
    gate.save_weights(str(out / "motion.safetensors"))
    return vocab


def main():
    mx.set_cache_limit(100 * 2**20)
    mx.random.seed(4949)
    rng = np.random.default_rng(4949)
    arm = os.getenv("ARM", "v4")
    if arm not in ("v4", "v5", "v6"):
        raise ValueError(arm)
    out = T / arm
    out.mkdir(exist_ok=False)
    keys = motion(rng, out, arm == "v6")
    if arm == "v6":
        import shutil

        assert json.loads((T / "v4/model.json").read_text())["keys"] == keys
        for name in ["model.json", "match-4.safetensors"]:
            shutil.copyfile(T / "v4" / name, out / name)
        return
    rows = read(T / "manifest.jsonl")
    labels = sorted({n for r in rows if r["split"] == "fit" for n, *_ in r["labels"]})
    data = []
    for path in sorted((T / "tiles").glob("*.npz")):
        r = rows[int(path.stem.split("-")[0])]
        if r["split"] != "fit":
            continue
        with np.load(path) as a:
            y = np.zeros(len(labels), "i")
            for n, i in zip(a["names"], a["ids"]):
                y[labels.index(n)] = 1 + i
            data.append(
                (
                    a["rgb"],
                    a["attr"],
                    y,
                    1.0
                    if r["kind"] == "annotation"
                    else 2.0
                    if r["kind"] == "partial"
                    else 0.0,
                )
            )
    width = data[0][1].shape[1]
    meta = dict(labels=labels, keys=keys, width=width)
    (out / "model.json").write_text(json.dumps(meta, ensure_ascii=False))
    count = len(data)
    print("scenes", count, "targets", sum((v[2] > 0).sum() for v in data))
    net = Matcher(width, len(labels))
    step = nn.value_and_grad(
        net, lambda model, *args: loss(model, *args, reverse_loss=arm == "v5")
    )
    opt = AdamW(0.0025, weight_decay=0.008)
    for epoch in range(1, 33):
        ids = rng.permutation(count)
        losses = []
        for i in range(0, count, 16):
            batch = [data[k] for k in ids[i : i + 16]]
            n = max(len(r[0]) for r in batch)
            rgb = np.zeros((len(batch), n, 24, 24, 3), "uint8")
            attr = np.zeros((len(batch), n, width), "f")
            mask = np.zeros((len(batch), n), "f")
            for j, (im, f, y, weight) in enumerate(batch):
                rgb[j, : len(im)] = im
                attr[j, : len(im)] = f
                mask[j, : len(im)] = 1.0
            rgb = np.clip(
                rgb.astype("f")
                * rng.uniform(0.97, 1.03, (len(batch), 1, 1, 1, 1)).astype("f"),
                0,
                255,
            ).astype("uint8")
            y = np.stack([r[2] for r in batch])
            # Suppress incidental position cues by preventing memorization of colors on some updates.
            rgb[rng.random(len(rgb)) < (0.08 if arm == "v5" else 0.17)] = 128
            v, g = step(
                net,
                *map(
                    mx.array,
                    [rgb, attr, mask, y, np.array([r[3] for r in batch], dtype="f")],
                ),
            )
            opt.update(net, g)
            mx.eval(net.parameters(), opt.state, v)
            losses.append(v.item())
        if epoch in [4, 8, 16, 24, 32]:
            net.save_weights(str(out / f"match-{epoch}.safetensors"))
        print(
            epoch,
            round(float(np.mean(losses)), 6),
            round(mx.get_peak_memory() / 2**30, 3),
            flush=True,
        )


def loss(m, rgb, attr, mask, y, complete, reverse_loss):
    b, n = mask.shape
    values = m(rgb.reshape(-1, 24, 24, 3), attr.reshape(-1, attr.shape[-1])).reshape(
        b, n, -1
    )
    logits = mx.where(mask[:, :, None] > 0, values, -1e5)
    scores = mx.concatenate(
        [mx.broadcast_to(m.null, (b, 1, len(m.null))), logits], 1
    ).transpose(0, 2, 1)
    ce = nn.losses.cross_entropy(scores, y, reduction="none")
    if not reverse_loss:
        return mx.mean(
            mx.sum(ce * mx.where(y > 0, 1.0, 0.06 * (complete[:, None] == 1)), axis=1)
            / (mx.sum(y > 0, axis=1) + 1)
        )
    # Treat absence as evidence only in the label family annotated by that record.
    task = mx.mean(
        mx.sum(ce * mx.where(y > 0, 1.0, 0.05 * (complete[:, None] == 1)), axis=1)
        / (mx.sum(y > 0, axis=1) + 1)
    )
    # A frequent failure is predicting two names for one region. Supervise reverse matching too.
    ref = mx.arange(1, n + 1)[None, :, None] == y[:, None, :]
    positive = mx.any(ref, axis=-1)
    target = mx.argmax(ref.astype(mx.int32), axis=-1)
    reverse = nn.losses.cross_entropy(values, target, reduction="none")
    return task + 0.5 * mx.sum(reverse * positive) / mx.maximum(1, mx.sum(positive))


if __name__ == "__main__":
    main()
