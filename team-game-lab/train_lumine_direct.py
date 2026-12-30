"""Refit Lumine2's four-way action head on pooled visual features."""
from collections import Counter
import sys
import numpy as np
import mlx.core as mx
import mlx.nn as nn
from mlx.optimizers import AdamW
from link_reader import MenuGate
from compact_act_server import check_memory


def train(cache, output):
    mx.random.seed(40)
    data = np.load(cache, allow_pickle=False)
    x, y = data['x'], data['y']
    split, group = data['split'], data['group']
    train = split == 'train'
    if set(y[train]) != {0, 1, 2, 3} or not np.any(train & (group == 'gameplay')):
        raise ValueError('Training needs field examples and all three menu classes')
    X, Y = mx.array(x[train]), mx.array(y[train], dtype=mx.int32)
    strata = [int(i) if g != 'gameplay' else -1 for i, g in zip(y[train], group[train])]
    counts = Counter(strata)
    print('train', counts)
    weights = mx.array([len(strata) / (len(counts) * counts[k]) for k in strata])
    model = MenuGate()
    opt = AdamW(0.002, weight_decay=0.01)

    def loss(net):
        return mx.mean(weights * nn.losses.cross_entropy(net(X), Y))

    step = nn.value_and_grad(model, loss)
    for i in range(120):
        if i % 20 == 0:
            check_memory()
        value, grads = step(model)
        opt.update(model, grads)
        mx.eval(model.parameters(), opt.state, value)
    model.save_weights(str(output))
    predicted = np.asarray(mx.argmax(model(mx.array(x)), axis=-1))
    for name in sorted(set(split)):
        sel = split == name
        print(name, int(sum(predicted[sel] == y[sel])), int(sum(sel)),
              Counter(zip(y[sel].tolist(), predicted[sel].tolist())))


if __name__ == '__main__':
    train(*sys.argv[1:])
