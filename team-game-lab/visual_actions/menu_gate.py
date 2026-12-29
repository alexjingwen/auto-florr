"""Optional whole-frame menu classifier. Only vetoes a proposed action."""

from collections import Counter

from mlx.optimizers import AdamW

from link_model import guard, mx, nn, roles

menu = ("开始", "继续", "确定")


def pool(z):
    x = mx.fast.rms_norm(z.astype(mx.float32), None, 1e-5)
    return mx.mean(x, axis=(0, 1))


class MenuGate(nn.Module):
    def __init__(self):
        super().__init__()
        self.classify = nn.Linear(4096, 1 + len(menu))

    def __call__(self, x):
        return self.classify(mx.fast.rms_norm(x, None, 1e-5))

    def allows(self, z, text):
        label = text.removeprefix("点击")
        if label not in menu:
            return True
        p = mx.softmax(self(pool(z)[None]), axis=-1)[0, menu.index(label) + 1].item()
        return p >= 0.85


def train():
    from fit_link import dataset

    guard(True)
    mx.random.seed(29)
    xs, ys = [], []
    for i, (split, info, row) in enumerate(dataset()):
        if split != "train":
            continue
        if i % 50 == 0:
            guard()
        x = pool(row[1])
        mx.eval(x)
        xs.append(x)
        ys.append(
            1 + menu.index(roles[int(row[2][0].item())]) if info[0] == "florr" else 0
        )
    classes = Counter(ys)
    if len(classes) != len(menu) + 1:
        raise RuntimeError("Missing training class")
    print(classes)
    X, Y = mx.stack(xs), mx.array(ys)
    weights = mx.array([len(ys) / len(classes) / classes[y] for y in ys])
    model = MenuGate()
    opt = AdamW(0.002, weight_decay=0.01)

    def cost(m):
        return mx.mean(weights * nn.losses.cross_entropy(m(X), Y))

    fn = nn.value_and_grad(model, cost)
    for i in range(120):
        if i % 20 == 0:
            guard()
        value, grad = fn(model)
        opt.update(model, grad)
        mx.eval(model.parameters(), opt.state, value)
        if i % 20 == 19:
            print(i + 1, round(value.item(), 5))
    model.save_weights("menu.safetensors")
    print("MLX peak GiB", round(mx.get_peak_memory() / 2**30, 3))


if __name__ == "__main__":
    train()
