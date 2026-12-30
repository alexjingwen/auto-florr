"""Preference learning over a joint distribution of gestures and visual endpoints."""

from pathlib import Path
import os, json, sys, hashlib, collections
import cv2, numpy as np, mlx.core as mx, mlx.nn as nn
from mlx.optimizers import AdamW
from packet43 import R, text, guard, parse_action, region_for

HOME = Path.home() / ".dsh/team-game/training"
CODE = Path(__file__).resolve().parents[1]
LAB = Path(os.environ.get("LINK_LAB", CODE / "visual_actions")).resolve()
RUN = Path.cwd()
sys.path[:0] = [str(CODE), str(CODE / "button_lab")]
import word_actor as W, link_reader as L, button_actor as B, florr_actor
from vision import tower


def similar(prompt, words):
    # Unigram and bigram similarities. No term is assigned any action.
    def grams(s, n):
        return set(s[i : i + n] for i in range(len(s) - n + 1))

    return np.array(
        [
            [
                len(grams(w, n) & grams(prompt, n)) / max(1, len(grams(w, n)))
                for n in (1, 2)
            ]
            for w in words
        ],
        np.float32,
    )


class Vision:
    def __init__(self):
        guard(True)
        self.v = tower()
        self.c = B.Cursor()
        self.c.load_weights(str(HOME / "visual_actions/cursor.safetensors"))
        self.g = L.Link()
        self.g.load_weights(str(HOME / "tune41/offset.safetensors"))
        self.c.eval()
        self.g.eval()
        self.word = W.load(
            HOME / "policy38/glyph32.safetensors", expanded=True, wide=True
        )

    def features(self, im, marked, cache=None):
        h, w = im.shape[:2]
        rgb = L.pixels(im)
        if cache and cache.is_file():
            z = mx.load(str(cache))["z"]
        else:
            z = L.encode(self.v, rgb)
        a, b = self.g(mx.array(rgb)[None], z[None])
        scores, delta = np.asarray(a[0]), np.asarray(b[0])
        coords = L.decode(scores, delta, range(len(L.roles)), w, h)
        # Keep every visual channel; no confidence veto, string routing or fallback.
        labels = W.PANEL_WORDS
        words = np.zeros((len(labels), 3))
        parts = list(W.proposals(im, whole=True, wide=True))
        if parts:
            tiles, positions = zip(*parts)
            p, d = W.classify(self.word, np.stack(tiles))
            indices = p.argmax(axis=0)
            for i, j in enumerate(indices):
                x, y, height = positions[j]
                u, v = d[j]
                words[i] = [x + height * u, y + height * v, p[j, i]]
        x, y, _ = B.locate(self.c, marked)
        hypotheses = np.vstack(([[x, y, 1]], coords, words))
        offsets = np.rint(hypotheses[:, :2] - np.array([x, y])).astype("i")
        conf = hypotheses[:, 2].astype("f")
        conf[1 : 1 + len(coords)] /= 10
        return offsets, conf, np.asarray(L.pool(z).astype(mx.float32))


def tasks():
    # Keep only verified historical actions. Goals are text-only training prompts.
    for group in ("train", "blank"):
        for r in map(
            json.loads, (LAB / group / "scores.jsonl").read_text().splitlines()
        ):
            if not (r["hit"] or r.get("negative")):
                continue
            if (
                r["episode"] % 5 == 4
                if r["game"] == "mine"
                else int(r["key"].split("-")[-1]) % 7 == 6
            ):
                continue
            f = LAB / group / (r["key"] + ".png")
            cache = (
                LAB
                / "cache"
                / (
                    hashlib.sha256(str(f.relative_to(LAB)).encode()).hexdigest()
                    + ".safetensors"
                )
            )
            goal = {
                "mine": "点击未翻开的格子",
                "dock": "拖动飞船到港口",
                "harbor": "拖动飞船到港口",
            }.get(r["game"], "点击目标")
            img = cv2.imread(str(f))
            marked = img.copy()
            florr_actor.draw_cursor(marked, (r["x"], r["y"]))
            cmd = r["cmd"]
            xy = (cmd.get("dx", 0), cmd.get("dy", 0))
            action = [[], [], [], [], [], []]
            if r["hit"] and not cmd.get("drag"):
                action[0] = ["LB"]
            yield img, marked, cache, goal, xy, action, None, r["game"]
    for i, r in enumerate(json.loads((R / "manifest.json").read_text())):
        if r["split"] != "train" or r["group"] == "menu":
            continue
        if r["group"] == "arcade" and i % 3:
            continue
        image = cv2.imread(r["frame"])
        a = parse_action(r["action"])
        xy = [a["mouse"][s] for s in ("dx", "dy")]
        yield (
            image,
            image,
            None,
            r["goal"],
            xy,
            a["keys_33ms"],
            region_for(r),
            r["group"],
        )


def extract():
    os.umask(0o077)
    mx.set_cache_limit(128 * 2**20)
    model = Vision()
    dest = RUN / "cache"
    dest.mkdir(exist_ok=True)
    for i, (im, marked, cache, prompt, xy, action, region, g) in enumerate(tasks()):
        f = dest / f"{i:04d}.npz"
        if f.exists():
            continue
        if i % 20 == 0:
            guard()
        off, conf, z = model.features(im, marked, cache)
        tmp = f.with_suffix(".tmp.npz")
        np.savez(
            tmp,
            off=off,
            conf=conf,
            z=z,
            meta=json.dumps([prompt, xy, action, region, g]),
        )
        tmp.replace(f)
        if i % 50 == 0:
            print(i, g, round(mx.get_peak_memory() / 2**30, 3), flush=True)
    print("done", i + 1, flush=True)


from hit_reward import click_reward
from packet43 import raw

WORDS = ["", *L.roles, *W.PANEL_WORDS]


def inputs(off, conf, z, prompt, augment=False, refined=False):
    sim = similar(prompt, WORDS)
    distances = np.linalg.norm(off, axis=1)
    proximity = np.log1p(distances) if augment else []
    if refined:
        # Keep motion cues on a comparable scale with the learned visual scores.
        proximity = np.exp(-distances / (np.mean(distances) + 1e-5) * 10) * 3
    return (
        np.c_[
            np.eye(len(WORDS)),
            conf,
            sim,
            conf[:, None] * sim,
            np.linalg.norm(off, axis=1) / 900,
        ].astype("f"),
        np.r_[
            text(prompt) * 15,
            proximity,
            conf,
            sim.flatten(),
            (conf[:, None] * sim).max(axis=0) * 3,
            z,
        ].astype("f"),
    )


def drag_followups():
    # A recorded drag contains an approach followed by a held movement.
    # Recreate the second training observation with its cursor at the recorded pickup.
    for r in map(json.loads, (LAB / "train/scores.jsonl").read_text().splitlines()):
        cmd = r["cmd"]
        if not (r["hit"] and cmd.get("drag")) or int(r["key"].split("-")[-1]) % 7 == 6:
            continue
        yield [cmd["dx"], cmd["dy"]], cmd["drag"]


def examples(augment):
    # Pair a subset of training frames with actual observation-only tasks, across games.
    entries = []
    for f in sorted((RUN / "cache").glob("*.npz")):
        with np.load(f) as d:
            entries.append((d["off"], d["conf"], d["z"], *json.loads(str(d["meta"]))))
    waits = [
        (p, a)
        for o, c, z, p, xy, a, r, g in entries
        if g == "instruction" and not any(a) and not any(xy)
    ]
    drag = iter(drag_followups())
    for i, e in enumerate(entries):
        yield e
        if augment:
            off, conf, z, p, xy, a, region, g = e
            # Training-only paraphrases. Never consulted by inference.
            if g in ("dock", "harbor") and any(xy):
                approach, held = next(drag)
                assert approach == xy
                for prompt in [p, "将飞船拖进港口", "按住飞船拖至港口再放下"]:
                    if prompt != p:
                        yield off, conf, z, prompt, xy, a, region, g
                    second = off - np.array(approach)
                    second[0] = 0
                    yield (
                        second,
                        conf,
                        z,
                        prompt,
                        held,
                        [["LB"] for _ in range(6)],
                        None,
                        "held",
                    )
            if g == "mine":
                for prompt in [
                    "选择未打开的格子",
                    "单击未翻开的格子",
                    "扫雷，选择一个未翻开的方格",
                    "找安全的格子并点击",
                ]:
                    yield off, conf, z, prompt, xy, a, region, g
        if i % 4 == 0 and (any(e[4]) or any(e[5])):
            p, a = waits[(i // 4) % len(waits)]
            yield (*e[:3], p, [0, 0], a, None, "observation")


class Ranker(nn.Module):
    def __init__(self, width, gestures):
        super().__init__()
        self.context_proj = nn.Linear(width, 96)
        self.token = nn.Linear(len(WORDS) + 6, 64)
        self.joint = nn.Linear(160, 64)
        self.out = nn.Linear(64, gestures)
        self.skip = nn.Linear(96, gestures)
        self.attend = nn.Linear(64, 1)

    def __call__(self, locations, state):
        context = nn.gelu(self.context_proj(state))
        l = nn.gelu(self.token(locations))
        u = mx.repeat(context[:, None], locations.shape[1], axis=1)
        features = nn.gelu(self.joint(mx.concatenate((u, l), axis=-1)))
        return (
            self.out(features) + self.skip(context)[:, None] + self.attend(features)
        ).reshape(len(state), -1)


def train():
    guard(True)
    mx.set_cache_limit(120 * 2**20)
    refined = "--confirm" in sys.argv
    augment = refined or "--sequence" in sys.argv
    rows = list(examples(augment))
    print("training", collections.Counter(e[-1] for e in rows))
    vocab = sorted(set(json.dumps(e[5]) for e in rows))
    (RUN / "visual_vocab.json").write_text(json.dumps(vocab))
    data = []
    for off, conf, z, prompt, xy, a, region, g in rows:
        inactive = not any(a) and not any(xy)
        cost = np.full((len(off), len(vocab)), 2.5, dtype="f")
        for k, keys in enumerate(vocab):
            if not any(json.loads(keys)):
                cost[0, k] = 0 if inactive else 2
        k = vocab.index(json.dumps(a))
        if region:
            origin = np.array(region["origin"])
            cost[:, k] = [
                1 - click_reward(origin + pt, region["box"], region["others"])
                for pt in off
            ]
        elif any(xy):
            # Point-only historical demonstrations have no validated button extent.
            dist = np.linalg.norm(off - xy, axis=1)
            cost[:, k] = dist / (20 + dist) * 2.5
        else:
            cost[0, k] = 0
        data.append(
            (
                *inputs(off, conf, z, prompt, augment, refined),
                cost.flatten(),
                float(inactive),
                vocab.index(json.dumps(a)),
            )
        )
    loc, x, cost, inactive, gesture = [
        mx.array(np.stack(v), mx.float32) for v in zip(*data)
    ]
    mean = mx.mean(x[:, -4096:], axis=0)
    std = mx.sqrt(((x[:, -4096:] - mean) ** 2).mean(axis=0) + 0.001)
    mx.save_safetensors(str(RUN / "visual_norm.safetensors"), dict(mean=mean, std=std))
    x = normalize(x, mean, std)
    modes = (
        [("seq43", 1.0), ("safe43", 2.5)]
        if augment
        else [("vision43", 1.0), ("cautious43", 2.5)]
    )
    if refined:
        modes = [("transfer43", 1.7)]
    for tag, wait in modes:
        mx.random.seed(431)
        net = Ranker(x.shape[1], len(vocab))
        opt = AdamW(0.002, weight_decay=0.025)

        def loss(m, idx):
            state = x[idx]
            if refined:
                state = state * (mx.random.uniform(shape=state.shape) > 0.13) / 0.87
            score = m(loc[idx], state)
            target = cost[idx]
            equivalent = target == target.min(axis=1, keepdims=True)
            correct = mx.logsumexp(mx.where(equivalent, score, -1e9), axis=1)
            ce = mx.logsumexp(score, axis=1) - correct
            risk = mx.sum(mx.softmax(score, axis=1) * target, axis=1)
            if refined:
                # The input gesture can still be correct if the position is ambiguous.
                marginal = mx.logsumexp(score.reshape(len(idx), -1, len(vocab)), axis=1)
                ce = ce + 0.85 * nn.losses.cross_entropy(
                    marginal, gesture[idx].astype(mx.int32), reduction="none"
                )
            return mx.mean((ce + 0.6 * risk) * (1 + (wait - 1) * inactive[idx]))

        step = nn.value_and_grad(net, loss)
        for epoch in range(40):
            guard()
            if epoch == 30:
                opt.learning_rate = 0.0004
            idx = mx.random.permutation(len(x))
            for j in range(0, len(x), 48):
                v, grad = step(net, idx[j : j + 48])
                opt.update(net, grad)
                mx.eval(net.parameters(), opt.state, v)
            if epoch % 10 == 9:
                print(
                    tag,
                    epoch + 1,
                    loss(net, mx.arange(len(x))).item(),
                    mx.get_peak_memory() / 2**30,
                    flush=True,
                )
        net.save_weights(str(RUN / (tag + ".safetensors")))


def normalize(x, mean, std):
    return mx.concatenate(
        [x[:, :-4096], mx.clip((x[:, -4096:] - mean) / std, -5, 5) * 0.045], axis=-1
    )


class VisualPolicy:
    def __init__(self, run, augment=False, vision=None, refined=False):
        self.refined = refined
        self.augment = augment
        self.vision = vision or Vision()
        self.vocab = json.loads((run / "visual_vocab.json").read_text())
        self.norm = mx.load(str(run / "visual_norm.safetensors"))
        self.nets = {}
        for name in (
            ("transfer43",)
            if refined
            else ("seq43", "safe43")
            if augment
            else ("vision43", "cautious43")
        ):
            f = str(run / (name + ".safetensors"))
            net = Ranker(mx.load(f)["context_proj.weight"].shape[1], len(self.vocab))
            net.load_weights(f)
            net.eval()
            self.nets[name] = net
        self.old = (
            VisualPolicy(run.parent / "visual", False, self.vision) if augment else None
        )

    def run(self, frame, goal):
        marked = cv2.imread(frame)
        clean = cv2.imread(str(Path(frame).with_name("view.png")))
        off, conf, z = self.vision.features(clean, marked)
        out = self.decode(off, conf, z, goal)
        if self.old:
            out["vision43"] = self.old.decode(off, conf, z, goal)["vision43"]
        return out

    def decode(self, off, conf, z, goal):
        loc, x = [
            mx.array(a[None])
            for a in inputs(off, conf, z, goal, self.augment, self.refined)
        ]
        x = normalize(x, **self.norm)
        result = {}
        for name, net in self.nets.items():
            pos, k = divmod(mx.argmax(net(loc, x)).item(), len(self.vocab))
            result[name] = raw(
                json.dumps([True, 0, json.loads(self.vocab[k])]), off[pos].tolist()
            )
        return result


if __name__ == "__main__":
    if "--extract" in sys.argv:
        extract()
    else:
        train()
