"""Refine tap versus hold. Constrain updates to text input columns only."""

from train46 import (
    fresh,
    gesture,
    features_at,
    records,
    key,
    cache,
    failed,
    model,
    prepare,
    np,
    mx,
    nn,
    AdamW,
    V,
    T,
    D,
    Candidate,
    replay,
)


def contrasts(rng):
    views = list(
        {
            key(r): cache(r)
            for r in records("run1")
            if r["episode"][:2] in ("00", "01")
        }.values()
    )
    data = []
    for long, phrases in [
        (
            False,
            "轻按空格键|按空格切换当前方格|按空格键切换光标处的灯|空格键按一下|按空格键熄灭灯光|按下空格键|点按空格切换灯|按空格键一次|按空格切换灯光|按 Space 跳跃|按空格关灯|按空格操作|按Space切换灯",
        ),
        (True, "持续按住空格键|长按空格|空格键保持按住|按住空格键上浮|按住空格跳跃"),
    ]:
        for p in phrases.split("|"):
            for _ in range(10):
                data.append(
                    (
                        *features_at(rng.choice(views)),
                        p,
                        [0, 0],
                        gesture("Space", long),
                        None,
                        "tap_hold",
                    )
                )
    return data


def train():
    V.guard(True)
    ref = model()
    name = "replay44-46-16"
    actor = Candidate(ref, [name])
    net = actor.nets[name]
    rng = np.random.default_rng(4672)
    data = contrasts(rng)
    n = len(data)
    data += list(fresh())
    data.extend(e for e in replay() if rng.random() < 0.118)
    for e in failed():
        data.append((*e, [0, 0], gesture(), None, "no_target"))
    loc, x, cost, gid, _ = prepare(actor.vocab, actor.pan, lambda: iter(data))
    x = V.normalize(x, **actor.norm)
    base = mx.stop_gradient(net(loc, x))
    mx.eval(base)

    def loss(m):
        y = m(loc, x)
        ce = nn.losses.cross_entropy(y[:n], gid[:n].astype(mx.int32), reduction="mean")
        kl = mx.mean(
            mx.sum(
                mx.softmax(base[n:], axis=1)
                * (nn.log_softmax(base[n:], axis=1) - nn.log_softmax(y[n:], axis=1)),
                axis=1,
            )
        )
        return ce + 20 * kl

    step = nn.value_and_grad(net, loss)
    opt = AdamW(0.00035, weight_decay=0)
    mask = (mx.arange(x.shape[1]) < 1536)[None]
    for i in range(20):
        v, g = step(net)
        opt.update(
            net, {"context_proj": {"weight": g["context_proj"]["weight"] * mask}}
        )
        mx.eval(net.parameters(), opt.state, v)
        if i + 1 in (5, 10, 20):
            print(i + 1, v.item(), mx.get_peak_memory() / 2**30)
            file = f"replay44-46-t{i + 1}.safetensors"
            net.save_weights(str(T / file))
            if not (D / file).exists():
                (D / file).symlink_to(T / file)
            assert (D / file).samefile(T / file)


if __name__ == "__main__":
    train()
