"""Train a conditional gesture decoder from visual word features and panel demonstrations."""

from collections import defaultdict, Counter
import json
from pathlib import Path
import sys
import numpy as np
import mlx.core as mx
import mlx.nn as nn
from mlx.optimizers import AdamW

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
sys.path.insert(
    1, str(LAB if (LAB / "button_actor.py").exists() else LAB.parent / "AutoPlay")
)
from compact_act_server import check_memory
from lumine_protocol import parse_action
from link_reader import MenuGate, menu
from localize41 import Gesture


def train(cache, menu_file, manifest, dest):
    check_memory(loading=True)
    mx.random.seed(410)
    d = np.load(cache, allow_pickle=False)
    panel = defaultdict(list)
    for r in json.loads(manifest.read_text()):
        if r["split"] == "train" and r["group"] == "panel":
            a = parse_action(r["action"])
            # Position is learned separately. No coordinates belong in the action vocabulary.
            packet = dict(keys=a["keys_33ms"], wheel=a["mouse"]["wheel"])
            panel[r["active"]].append(json.dumps(packet, sort_keys=True))
    if not panel[True] or not panel[False]:
        raise ValueError("Both active and inactive demonstrations are needed")
    vocab = sorted(set(panel[True] + panel[False]))
    examples = []
    counts = Counter()
    for i, y in enumerate(d["y"]):
        for req in range(1, len(menu) + 1):
            active = bool(y == req)
            # Pseudo-pairs use the observed action distribution for each intent.
            seq = panel[active]
            g = vocab.index(seq[counts[active] % len(seq)])
            examples.append((i, req, g))
            counts[active] += 1
    idx, req, target = np.array(examples).T
    split = d["split"][idx]
    train_rows = np.flatnonzero(split == "train")
    gate = MenuGate()
    gate.load_weights(str(menu_file))
    x = gate(mx.array(d["x"]))[mx.array(idx)]
    q, y = mx.array(req), mx.array(target)
    sel = mx.array(train_rows)
    freq = np.bincount(target[train_rows], minlength=len(vocab))
    weights = mx.array(
        len(train_rows) / (len(vocab) * freq[target[train_rows]]), dtype=mx.float32
    )
    net = Gesture(len(menu) + 1, len(vocab))
    opt = AdamW(0.012)

    def loss(model):
        return mx.mean(weights * nn.losses.cross_entropy(model(x[sel], q[sel]), y[sel]))

    step = nn.value_and_grad(net, loss)
    for n in range(120):
        if n % 30 == 0:
            check_memory()
        value, grads = step(net)
        opt.update(net, grads)
        mx.eval(net.parameters(), opt.state, value)
    pred = np.asarray(mx.argmax(net(x, q), axis=1))
    print(vocab, {k: len(v) for k, v in panel.items()})
    for name in sorted(set(split)):
        rows = split == name
        print(name, Counter(zip(target[rows].tolist(), pred[rows].tolist())))
    dest.mkdir(exist_ok=True, parents=True)
    net.save_weights(str(dest / "gestures.safetensors"))
    (dest / "gestures.json").write_text(json.dumps(list(map(json.loads, vocab))) + "\n")


if __name__ == "__main__":
    train(*map(Path, sys.argv[1:]))
