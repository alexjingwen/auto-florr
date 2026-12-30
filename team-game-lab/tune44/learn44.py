from pathlib import Path
from run44 import D
import visual43 as V
import numpy as np
import json
import mlx.core as mx
from collections import Counter
import mlx.nn as nn
from mlx.optimizers import AdamW
from hit_reward import click_reward
from packet43 import raw

BASE = D.parent / "tune43/confirm"


def packs():
    for f in sorted((D / "extra").glob("*.npz")):
        with np.load(f) as a:
            yield (a["off"], a["conf"], a["z"]), json.loads(str(a["meta"]))


def camera_examples():
    # Derive the scale of relative camera motion from server-acknowledged input,
    # then augment it by axis swaps and reflections for all backgrounds.
    steps = Path.home() / ".dsh/team-game/training/mc-20261226-160342/steps.jsonl"
    lengths = [
        np.linalg.norm(b["look"])
        for r in map(json.loads, open(steps))
        for b in r["ack"].get("applied", [])
        if "look" in b
    ]
    lengths = np.asarray(lengths)
    scale = np.median(lengths[lengths >= np.median(lengths)])
    for i, (name, verb) in enumerate(
        [("左", "左转"), ("右", "右转"), ("上", "抬头"), ("下", "低头")]
    ):
        for p in (
            f"向{name}转动视角",
            f"鼠标向{name}移动",
            f"视角向{name}",
            f"{verb}",
            f"{verb}看",
            f"往{name}看",
            f"向{name}看",
            f"向{name}调整准星",
            f"镜头向{name}",
            f"稍微{verb}",
            f"将视角向{name}移一点",
            f"向{name}瞄准",
        ):
            axis = np.eye(2)[i // 2] * (1 if i % 2 else -1)
            yield p, axis * scale


def pan_fit(camera_examples):
    p, y = zip(*camera_examples())
    a = np.stack(list(map(V.text, p)))
    return (a.T @ np.linalg.solve(a @ a.T + np.eye(len(a)) * 0.035, y)).astype("f")


def features(off, c, z, p, pan):
    loc, x = V.inputs(off, c, z, p, True, True)
    d = np.rint(V.text(p) @ pan).astype("i")
    out = np.zeros((len(loc) + 1, loc.shape[1] + 1), dtype="f")
    out[:-1, :-1] = loc
    out[-1, -1] = 1
    return out, x, np.vstack((off, d))


def gesture(k="", hold=False):
    return ([k.split()] * (6 if hold else 1) + [[]] * 6)[:6]


def examples(camera_examples=camera_examples):
    rows = list(V.examples(True))
    yield from rows
    views = []
    for f, info in packs():
        name, q, xy, yes, g = info
        if name == "archive":
            views.append(f)
        if name not in ("batch2", "batch4", "online"):
            continue
        for p in (
            [q]
            if name == "online"
            else [f"请按「{q}」。没有同名按钮时不要操作。", f"找到{q}并点击", q]
        ):
            yield *f, p, xy, gesture("LB" if yes else ""), None, name
    for path in sorted(D.glob("mc[12]/*.npz")):
        with np.load(path) as a:
            views.append((a["off"], a["conf"], a["z"]))
    # Pair historical gestures with varied goals. Never replay an unsuccessful
    # model response as a positive demonstration.
    rng = np.random.default_rng(44)
    pool = views + [e[:3] for e in rows[::10]]

    def sample():
        return pool[rng.integers(len(pool))]

    for k, hold, phrases in [
        (
            "W",
            True,
            "向前走|按住W|前进|长按W前进|向前移动|长按W靠近目标|按住W向前走|按住 W 往前移动|继续长按W|长按W键向前|向前靠近|往前走",
        ),
        (
            "LB",
            True,
            "按住鼠标左键|长按左键|长按鼠标左键|持续按住左键|长按左键采集|按住左键破坏方块|继续长按左键|左键长按|长按LB|一直按住鼠标左键",
        ),
        ("Space", False, "按空格跳跃|按下空格|点按空格键|按一下空格|跳跃"),
        ("A", False, "按A左移|点按A|按A向左移动|轻按A键"),
        ("D", False, "按D右移|点按D|按D向右移动|轻按D键"),
        ("LB", False, "点按左键|单击鼠标左键|原地单击|点一下左键"),
        (
            "",
            False,
            "等待|先观察，不要动|暂时停手|松开所有按键|保持不动|不操作|先别操作|不要输入|停下观察|等待画面更新",
        ),
    ]:
        for p in phrases.split("|"):
            for j in range(10):
                yield *sample(), p, [0, 0], gesture(k, hold), None, "pair"
    for p, xy in camera_examples():
        for j in range(6):
            yield *sample(), p, xy.tolist(), gesture(), None, "pan"
    for e in rows:
        if e[-1] in ("target", "mine", "instruction", "observation"):
            if e[-1] == "target":
                for p in ["点击青色靶子", "找到圆形靶子并单击", "单击青色圆形目标"]:
                    yield *e[:3], p, *e[4:]
            if e[-1] == "instruction":
                yield *sample(), *e[3:]


def prepare(vocab, pan, examples):
    rows = []
    for o, c, z, p, xy, a, reg, g in examples():
        loc, x, off = features(o, c, z, p, pan)
        k = vocab.index(json.dumps(a))
        inactive = not any(a) and not any(xy)
        cost = np.full((len(off), len(vocab)), 2.5, "f")
        cost[0, vocab.index(json.dumps(gesture()))] = 2.0
        if reg:
            cost[:, k] = [
                1 - click_reward(np.array(reg["origin"]) + u, reg["box"], reg["others"])
                for u in off
            ]
        elif any(xy):
            dist = np.linalg.norm(off - xy, axis=1)
            cost[:, k] = 2.5 * dist / (20 + dist)
            if g != "pan":
                cost[-1, k] = 2.5
        else:
            cost[0, k] = 0.0
        rows.append((loc, x, cost.flatten(), k, float(inactive), g))
    print(Counter(r[-1] for r in rows), flush=True)
    return [mx.array(np.stack(v), mx.float32) for v in list(zip(*rows))[:-1]]


def train(stage="initial", source=examples, camera=camera_examples):
    refined = stage != "initial"
    balanced = stage in ("balance", "replay")
    V.guard(True)
    vocab = json.loads((BASE / "visual_vocab.json").read_text())
    if refined:
        vocab.extend(json.dumps(gesture(k, True)) for k in ["Space", "W Space", "S"])
        (D / "extended.json").write_text(json.dumps(vocab))
    pan = pan_fit(camera)
    np.save("balance_pan.npy" if balanced else "pan.npy", pan)
    loc, x, cost, gesture_id, wait = prepare(vocab, pan, source)
    norm = mx.load(str(BASE / "visual_norm.safetensors"))
    x = V.normalize(x, **norm)
    for tag, drop, seed in (
        [("replay44", 0.51, 450)]
        if stage == "replay"
        else [("balance44", 0.58, 449)]
        if balanced
        else [("wide44", 0.2, 447), ("mixed44", 0.52, 448)]
        if refined
        else [("joint44", 0.2, 441), ("robust44", 0.6, 442)]
    ):
        mx.random.seed(seed)

        class Net(V.Ranker):
            def __init__(self):
                super().__init__(x.shape[1], len(vocab))
                self.token = nn.Linear(loc.shape[-1], 64)

        m = Net()
        params = mx.load(str(BASE / "transfer43.safetensors"))
        params["token.weight"] = mx.concatenate(
            [params["token.weight"], mx.zeros((64, 1))], axis=1
        )
        if refined:
            for layer in ["skip", "out"]:
                for attr in ["weight", "bias"]:
                    k = layer + "." + attr
                    params[k] = mx.concatenate(
                        [params[k], getattr(getattr(m, layer), attr)[-3:]], axis=0
                    )
        m.load_weights(list(params.items()))
        opt = AdamW(0.0014, weight_decay=0.025)

        def loss(net, idx):
            a = x[idx]
            ctx = a[:, -4096:]
            ctx = ctx * (mx.random.uniform(shape=(len(idx), 1)) > drop)
            a = mx.concatenate([a[:, :-4096], ctx], axis=-1)
            a = a * (mx.random.uniform(shape=a.shape) > 0.13) / 0.87
            score = net(loc[idx], a)
            target = cost[idx]
            equiv = target == target.min(axis=1, keepdims=True)
            ce = mx.logsumexp(score, axis=1) - mx.logsumexp(
                mx.where(equiv, score, -1e9), axis=1
            )
            risk = mx.sum(mx.softmax(score, axis=1) * target, axis=1)
            marginal = mx.logsumexp(score.reshape(len(idx), -1, len(vocab)), axis=1)
            aux = nn.losses.cross_entropy(
                marginal, gesture_id[idx].astype(mx.int32), reduction="none"
            )
            return mx.mean((ce + 0.7 * risk + 0.85 * aux) * (1 + 0.5 * wait[idx]))

        step = nn.value_and_grad(m, loss)
        for epoch in range(22):
            V.guard()
            if epoch == 16:
                opt.learning_rate = 0.00038
            order = mx.random.permutation(len(x))
            for j in range(0, len(x), 64):
                value, grad = step(m, order[j : j + 64])
                opt.update(m, grad)
                mx.eval(m.parameters(), opt.state, value)
            if epoch in [4, 9, 15, 21]:
                print(
                    tag,
                    epoch + 1,
                    round(value.item(), 4),
                    mx.get_peak_memory() / 2**30,
                    flush=True,
                )
                m.save_weights(str(D / (tag + "-" + str(epoch + 1) + ".safetensors")))


class Candidate:
    def __init__(self, m, tags):
        self.vision = m.vision
        self.vocab = m.vocab
        self.norm = m.norm
        if len({t.startswith(("balance44", "replay44")) for t in tags}) != 1:
            raise ValueError("incompatible camera encoders")
        self.pan = np.load(
            D
            / (
                "balance_pan.npy"
                if tags[0].startswith(("balance44", "replay44"))
                else "pan.npy"
            )
        )
        self.nets = {}
        for tag in tags:
            weights = mx.load(str(D / (tag + ".safetensors")))
            if self.nets and len(weights["out.bias"]) != len(self.vocab):
                raise ValueError("incompatible gesture vocabularies")
            if len(weights["out.bias"]) != len(self.vocab):
                self.vocab = json.loads((D / "extended.json").read_text())
            assert len(self.vocab) == len(weights["out.bias"])
            net = V.Ranker(weights["context_proj.weight"].shape[1], len(self.vocab))
            net.token = nn.Linear(weights["token.weight"].shape[1], 64)
            net.load_weights(list(weights.items()))
            net.eval()
            self.nets[tag] = net

    def decode(self, o, c, z, p):
        loc, x, off = features(o, c, z, p, self.pan)
        x = V.normalize(mx.array(x[None]), **self.norm)
        out = {}
        for name, net in self.nets.items():
            pos, k = divmod(
                mx.argmax(net(mx.array(loc[None]), x)).item(), len(self.vocab)
            )
            out[name] = raw(
                json.dumps([True, 0, json.loads(self.vocab[k])]), off[pos].tolist()
            )
        return out


if __name__ == "__main__":
    train()
