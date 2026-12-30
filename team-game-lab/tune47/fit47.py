"""Fit on verified joint trajectories. Augmentations stay separate and are logged."""

from train47 import (
    T,
    TAG,
    V,
    model,
    Candidate,
    prepare,
    gesture,
    replay,
    failed,
    D,
    np,
    mx,
    nn,
    AdamW,
    features_at,
)
import os, json


def read():
    return list(map(json.loads, (T / "fit.jsonl").read_text().splitlines()))


def supervised(data):
    for r in data:
        a = r["target"]
        xy = [a["mouse"][u] for u in ["dx", "dy"]]
        yield (
            *features_at(r["features"]),
            r["goal"],
            xy,
            a["keys_33ms"],
            None,
            r["evidence"],
        )


def augment(data):
    rng = np.random.default_rng(9071)
    src = [
        r
        for r in data
        if r["game"] == "mc" and r["evidence"] in ("press", "wrong_gesture")
    ]
    aux = []
    for r in src:
        for obj in ["目标", "土块", "方块", "原木", "树木", "草方块"]:
            phrase = (
                rng.choice(
                    [
                        "左键挖",
                        "按左键挖",
                        "按住左键采集",
                        "左键采集",
                        "继续按住左键挖",
                        "持续左键挖掘",
                        "持续按左键破坏",
                    ]
                )
                + obj
            )
            aux.append(dict(r, goal=phrase, annotation="paraphrase"))
    for r in data:
        if r["game"] == "lights" and r["evidence"] == "gain":
            for phrase in ["按空格切换当前灯", "空格键按一次", "按空格切换灯光"]:
                aux.append(dict(r, goal=phrase, annotation="paraphrase"))
    with (T / "augmentation.jsonl").open("w") as f:
        for v in aux:
            print(
                json.dumps(dict(id=v["id"], prompt=v["goal"], type=v["annotation"])),
                file=f,
            )
    yield from supervised(aux)


def train():
    V.guard(True)
    rng = np.random.default_rng(4751)
    a = Candidate(model(), [TAG])
    net = a.nets[TAG]
    frozen = os.getenv("TEXT_ONLY") == "1"
    full = os.getenv("FULL") == "1"
    dat = (
        list(map(json.loads, (T / "full_fit.jsonl").read_text().splitlines()))
        if full
        else read()
    )
    joint = list(supervised(dat))
    aug = list(augment(dat))
    extra = joint + aug
    old = [e for e in replay() if rng.random() < 0.14]
    for e in failed():
        old.append((*e, [0, 0], gesture(), None, "old_negative"))
    n = len(extra)
    loc, x, cost, gid, _ = prepare(a.vocab, a.pan, lambda: iter(extra + old))
    x = V.normalize(x, **a.norm)
    base = mx.stop_gradient(net(loc, x))
    mx.eval(base)
    print("joint / augment / old", len(joint), len(aug), len(old))

    def loss(m):
        y = m(loc, x)
        t = cost[:n]
        s = y[:n]
        eq = t == t.min(axis=1, keepdims=True)
        ce = mx.logsumexp(s, axis=1) - mx.logsumexp(mx.where(eq, s, -1e9), axis=1)
        risk = mx.sum(mx.softmax(s, axis=1) * t, axis=1)
        marginal = mx.logsumexp(s.reshape(n, -1, len(a.vocab)), axis=1)
        key = nn.losses.cross_entropy(
            marginal, gid[:n].astype(mx.int32), reduction="none"
        )
        kl = mx.mean(
            mx.sum(
                mx.softmax(base[n:], axis=1)
                * (nn.log_softmax(base[n:], axis=1) - nn.log_softmax(y[n:], axis=1)),
                axis=1,
            )
        )
        return mx.mean(ce + 0.85 * risk + 0.8 * key) + 12 * kl

    step = nn.value_and_grad(net, loss)
    opt = AdamW(0.00028, weight_decay=0 if frozen else 0.002)
    for i in range(48):
        v, g = step(net)
        if frozen:
            g = {
                "context_proj": {
                    "weight": g["context_proj"]["weight"]
                    * (mx.arange(x.shape[1]) < 1536)[None]
                }
            }
        opt.update(net, g)
        mx.eval(net.parameters(), opt.state, v)
        if i + 1 in [8, 16, 32, 48]:
            name = (
                "replay44-47-"
                + ("k" if full else "s" if frozen else "j")
                + str(i + 1)
                + ".safetensors"
            )
            net.save_weights(str(T / name))
            if not (D / name).exists():
                (D / name).symlink_to(T / name)
            assert (D / name).samefile(T / name)
            print(i + 1, v.item(), mx.get_peak_memory() / 2**30, flush=True)


if __name__ == "__main__":
    train()
