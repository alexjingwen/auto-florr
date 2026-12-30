"""Preference updates from clear instruction mismatches and confirmed real gestures."""

from live47 import T, TAG
from cache47 import rows
from run44 import model, D
from learn44 import Candidate, prepare, gesture, V
from preference44 import failed
from final44 import replay, features_at
import numpy as np, mlx.core as mx, mlx.nn as nn
from mlx.optimizers import AdamW


def new():
    # Historical matched press intent. Only the single-intent failures are annotated.
    source = rows("mc3")[0]
    assert any(x.get("lb") == "press" for x in source["receipt"]["applied"])
    press = source["action"]["keys_33ms"]
    for i in [6, 7, 9, 10, 12, 14, 16]:
        r = rows("mc1")[i]
        assert "挖" in r["goal"] and r["before"]["cursor"] == "grass_block"
        for p in (
            r["goal"],
            "按住左键挖目标",
            "左键挖方块",
            "持续左键采集",
            "左键挖掘",
            "长按左键挖土",
            "按住左键采集资源",
        ):
            yield *features_at(T / "mc1" / f"{i}.npz"), p, [0, 0], press, None, "intent"
    for name, ids in [("mc3", [0, 5, 9]), ("mc5", [0, 1])]:
        for i in ids:
            r = rows(name)[i]
            assert r["receipt"]["applied"]
            yield (
                *features_at(T / name / f"{i}.npz"),
                r["goal"],
                [0, 0],
                r["action"]["keys_33ms"],
                None,
                "receipt",
            )


def fit():
    V.guard(True)
    rng = np.random.default_rng(4701)
    m = model()
    actor = Candidate(m, [TAG])
    net = actor.nets[TAG]
    fresh = list(new())
    anchor = [e for e in replay() if rng.random() < 0.105]
    for e in failed():
        anchor.append((*e, [0, 0], gesture(), None, "old_negative"))
    for name in ["mc3", "mc4", "mc5"]:
        for r in rows(name):
            if r["goal"] == "按住鼠标右键":
                continue
            anchor.append(
                (
                    *features_at(T / name / f"{r['i']}.npz"),
                    r["goal"],
                    [0, 0],
                    gesture(),
                    None,
                    "old_policy",
                )
            )
    loc, x, cost, gid, _ = prepare(actor.vocab, actor.pan, lambda: iter(fresh + anchor))
    x = V.normalize(x, **actor.norm)
    base = mx.stop_gradient(net(loc, x))
    mx.eval(base)
    n = len(fresh)

    def loss(m):
        y = m(loc, x)
        ce = nn.losses.cross_entropy(y[:n], gid[:n].astype(mx.int32), reduction="mean")
        risk = mx.mean(mx.sum(mx.softmax(y[:n], axis=1) * cost[:n], axis=1))
        kl = mx.mean(
            mx.sum(
                mx.softmax(base[n:], axis=1)
                * (nn.log_softmax(base[n:], axis=1) - nn.log_softmax(y[n:], axis=1)),
                axis=1,
            )
        )
        return ce + 0.65 * risk + 32 * kl

    step = nn.value_and_grad(net, loss)
    opt = AdamW(0.00019, weight_decay=0)
    mask = (mx.arange(x.shape[1]) < 1536)[None]
    for k in range(32):
        v, g = step(net)
        opt.update(
            net, {"context_proj": {"weight": g["context_proj"]["weight"] * mask}}
        )
        mx.eval(net.parameters(), opt.state, v)
        if k + 1 in [4, 8, 16, 32]:
            file = f"replay44-47-{k + 1}.safetensors"
            net.save_weights(str(T / file))
            if not (D / file).exists():
                (D / file).symlink_to(T / file)
            assert (D / file).samefile(T / file)
            print(k + 1, v.item(), mx.get_peak_memory() / 2**30)


if __name__ == "__main__":
    fit()
