"""Dense cursor detector. At inference the input is the entire unscaled image."""

from common import *
import numpy as np
import cv2


class Cursor(nn.Module):
    def __init__(self):
        super().__init__()
        self.net = nn.Sequential(
            nn.Conv2d(1, 12, 5, stride=2, padding=2),
            nn.ReLU(),
            nn.Conv2d(12, 24, 5, stride=2, padding=2),
            nn.ReLU(),
            nn.Conv2d(24, 24, 5, padding=2),
            nn.ReLU(),
            nn.Conv2d(24, 3, 1),
        )

    def __call__(self, x):
        return self.net(x.astype(mx.float32) / 127.5 - 1)


def loss(m, x, idx, offset):
    out = m(x).reshape(len(x), -1, 3)
    s = out[:, :, 0]
    target = out[mx.arange(len(x)), idx]
    return mx.mean(mx.logsumexp(s, axis=1) - target[:, 0]) + 2 * mx.mean(
        (target[:, 1:] - offset) ** 2
    )


def locate(m, im):
    x = mx.array(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)[None, :, :, None])
    out = m(x)[0]
    i = mx.argmax(out[:, :, 0]).item()
    j, k = divmod(i, out.shape[1])
    dx, dy = out[j, k, 1:].tolist()
    return (k + dx) * 4, (j + dy) * 4, mx.softmax(out[:, :, 0].reshape(-1))[i].item()


def make(paths, n, seed):
    import florr_actor

    rng = random.Random(seed)
    images = []
    idx = []
    offset = []
    for i in range(n):
        if not i % 64:
            guard()
            bg = cv2.imread(str(rng.choice(paths)))
            h, w = bg.shape[:2]
        u, v = rng.randrange(w - 192), rng.randrange(h - 192)
        im = bg[v : v + 192, u : u + 192].copy()
        for _ in range(rng.randrange(4)):
            a, b = rng.randrange(150), rng.randrange(160)
            cv2.rectangle(
                im,
                (a, b),
                (a + 85, b + 32),
                tuple(rng.randrange(255) for _ in range(3)),
                -1,
            )
            cv2.putText(
                im,
                rng.choice(["Enter", "Back", "Retry", "Play"]),
                (a + 5, b + 23),
                0,
                0.6,
                (255, 255, 255),
                2,
            )
        x, y = rng.randrange(1, 176), rng.randrange(1, 176)
        florr_actor.draw_cursor(im, (x, y))
        images.append(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY))
        idx.append(y // 4 * 48 + x // 4)
        offset.append([x % 4 / 4, y % 4 / 4])
    return mx.array(np.stack(images)[..., None]), mx.array(idx), mx.array(offset)


if __name__ == "__main__":
    from mixed import source
    from mlx.optimizers import AdamW

    guard(True)
    bg, _ = source()
    paths = [
        bg[k][1]
        for k in json.loads(Path("backgrounds.json").read_text())[24:]
        if k in bg
    ]
    print("sources", len(paths))
    mx.random.seed(19)
    model = Cursor()
    data = make(paths, 4096, 179)
    opt = AdamW(0.002)
    fn = nn.value_and_grad(model, loss)
    for epoch in range(12):
        ids = mx.random.permutation(4096)
        for i in range(0, 4096, 32):
            if not i % 1024:
                guard()
            l, g = fn(model, *[x[ids[i : i + 32]] for x in data])
            opt.update(model, g)
            mx.eval(model.parameters(), opt.state, l)
        print(epoch + 1, l.item(), round(mx.get_peak_memory() / 2**30, 3))
        model.save_weights("cursor.safetensors")
