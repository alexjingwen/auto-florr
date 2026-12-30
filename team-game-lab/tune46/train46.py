"""Update only the general action ranker. Offline labels never enter inference."""

from dataset46 import records, key, cache, T
from learn44 import Candidate, prepare, gesture, V
from run44 import model, D
from preference44 import failed
from final44 import replay, features_at
import json, numpy as np, mlx.core as mx, mlx.nn as nn
from mlx.optimizers import AdamW

BASE = "replay44-anchor-16"


def verified(rows):
    prev = None
    for r in rows:
        if r["sent"] and r["score_delta"] > 0 and r["game"] != "runner":
            if (
                prev
                and prev["episode"] == r["episode"]
                and prev["step"] + 1 == r["step"]
                and prev["sha_after"] == r["sha"]
                and prev["sent"]
                and not any(prev["action"]["keys_33ms"])
                and r["game"] == "dock"
            ):
                yield prev, "setup"
            yield r, "gain"
        prev = r


def fresh():
    rng = np.random.default_rng(461)
    rows = [r for r in records("run1") if r["episode"][:2] in ("00", "01")]
    seen = set()
    with (T / "sources.jsonl").open("w") as f:
        for r, kind in verified(rows):
            if key(r) in seen:
                continue
            seen.add(key(r))
            print(json.dumps(dict(id=r["id"], kind=kind)), file=f)
            a = r["action"]
            phrases = [r["goal"]]
            if r["game"] == "dock":
                phrases += [
                    "拖动飞船到绿色圆圈",
                    "将飞船移入绿色圈内",
                    "把飞船送到港口",
                    "按住青色飞船移向绿色圆圈",
                ]
            if r["game"] == "mine":
                phrases = [
                    "点击未翻开的格子",
                    "试着点击一个安全格",
                    "点击任意格子探索安全区",
                ]
            for p in phrases:
                yield (
                    *features_at(cache(r)),
                    p,
                    [a["mouse"][u] for u in ["dx", "dy"]],
                    a["keys_33ms"],
                    None,
                    kind,
                )
    # Counterfactual keyboard supervision on actual backgrounds, not logged successes.
    views = list({key(r): cache(r) for r in rows}.values())
    for d, k in zip("上下左右", ["Up", "Down", "Left", "Right"]):
        for p in (
            f"按向{d}键换道。",
            f"按{d}方向键移动光标",
            f"按方向键{d}移动光标",
            f"按{d}键",
            f"向{d}移动一格",
            f"按Arrow{k}",
            f"按 Arrow{k} 移动",
            f"按{d}方向键",
            f"方向键向{d}",
            f"按向{d}键",
        ):
            for _ in range(5):
                yield (
                    *features_at(rng.choice(views)),
                    p,
                    [0, 0],
                    gesture(k),
                    None,
                    "contrast",
                )
    for p in ["按空格键切换当前灯", "按Space关灯", "按空格熄灯", "按空格键"]:
        for _ in range(6):
            yield (
                *features_at(rng.choice(views)),
                p,
                [0, 0],
                gesture("Space"),
                None,
                "contrast",
            )


def train(broad=False):
    V.guard(True)
    ref = model()
    actor = Candidate(ref, [BASE])
    net = actor.nets[BASE]
    new = list(fresh())
    rng = np.random.default_rng(463)
    old = [e for e in replay() if rng.random() < 0.20]
    for e in failed():
        old.append((*e, [0, 0], gesture(), None, "no_target"))
    if broad:
        from extra46 import extra

        new += list(extra(old))
    loc, x, cost, gid, _ = prepare(actor.vocab, actor.pan, lambda: iter(new + old))
    x = V.normalize(x, **actor.norm)
    base = mx.stop_gradient(net(loc, x))
    mx.eval(base)
    n = len(new)

    def loss(m, idx):
        y = m(loc[idx], x[idx])
        target = cost[idx]
        best = target == target.min(axis=1, keepdims=True)
        ce = mx.logsumexp(y, axis=1) - mx.logsumexp(mx.where(best, y, -1e9), axis=1)
        risk = mx.sum(mx.softmax(y, axis=1) * target, axis=1)
        aux = nn.losses.cross_entropy(
            mx.logsumexp(y.reshape(len(idx), -1, len(actor.vocab)), axis=1),
            gid[idx].astype(mx.int32),
            reduction="none",
        )
        kl = mx.sum(
            mx.softmax(base[idx], axis=1)
            * (nn.log_softmax(base[idx], axis=1) - nn.log_softmax(y, axis=1)),
            axis=1,
        )
        return mx.mean(mx.where(idx < n, ce + 0.75 * risk + 0.95 * aux, 9 * kl))

    step = nn.value_and_grad(net, loss)
    opt = AdamW(0.00036, weight_decay=0.01)
    for epoch in range(16):
        V.guard()
        order = rng.permutation(
            np.r_[
                np.arange(n),
                rng.choice(np.arange(n, len(x)), min(3 * n, len(old)), replace=False),
            ]
        )
        losses = []
        for i in range(0, len(order), 96):
            value, grad = step(net, mx.array(order[i : i + 96].astype("i")))
            opt.update(net, grad)
            mx.eval(net.parameters(), opt.state, value)
            losses.append(value.item())
        print(epoch + 1, np.mean(losses), mx.get_peak_memory() / 2**30, flush=True)
        if epoch + 1 in (3, 8, 16):
            name = (
                "replay44-46-"
                + ("b" if broad else "")
                + str(epoch + 1)
                + ".safetensors"
            )
            net.save_weights(str(T / name))
            if not (D / name).exists():
                (D / name).symlink_to(T / name)
            assert (D / name).samefile(T / name)


if __name__ == "__main__":
    import sys

    train("--broad" in sys.argv)
