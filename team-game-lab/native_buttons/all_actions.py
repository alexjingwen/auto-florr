from common import *
import math, statistics
from mlx.optimizers import Adam
from transformers import AutoTokenizer

guard(True)
tok = AutoTokenizer.from_pretrained(str(engine.ROOT), local_files_only=True)
rows = json.load(open("full.json"))
mixed = "--real" in sys.argv
if mixed:
    rows += json.loads(Path("real_train.json").read_text())
    for row in rows:
        row["game"] = "menu"
# Only train columns in observed action vocabulary. Keep protocol delimiters frozen.
tokens = {
    v
    for r in rows
    if r["split"] == "train"
    for v in tok.encode(r["action"], add_special_tokens=False)
}
ids = sorted(v for v in tokens if "<|" not in tok.decode([v]))
print("keys", [(i, tok.decode([i])) for i in ids])
# Frozen output projection only. Never allocate a second backbone.
file = json.loads((engine.ROOT / "model.safetensors.index.json").read_text())[
    "weight_map"
]["lm_head.weight"]
w = mx.load(str(engine.ROOT / file))["lm_head.weight"]
q = mx.quantize(w, group_size=64, bits=8)
mx.eval(q)
del w
mx.clear_cache()
sel = mx.array(ids)
cache = {}


def prepare(rows):
    for i, r in enumerate(rows):
        if r["id"] in cache:
            continue
        if i % 10 == 0:
            guard()
        d = mx.load(str(fp(r)))
        h, y = d["h"], d["y"]
        assert y.tolist() == tok.encode(
            r["action"] + "<|im_end|>", add_special_tokens=False
        )
        z = mx.quantized_matmul(h, *q, transpose=True, group_size=64, bits=8).astype(
            mx.float32
        )
        # One bucket represents mass outside the adapted columns. The CE difference
        # and KL are exact because the frozen logits never change.
        kept = z[:, sel]
        reference = mx.take_along_axis(z, y[:, None], axis=-1)[:, 0]
        z[:, sel] = -float("inf")
        other = mx.logsumexp(z, axis=-1, keepdims=True)
        b = mx.concatenate([kept, other], axis=1)
        target = mx.array([ids.index(t) if t in ids else len(ids) for t in y.tolist()])
        offset = mx.take_along_axis(b, target[:, None], axis=-1)[:, 0] - reference
        cache[r["id"]] = (h.astype(mx.float32), b, target, offset)
        mx.eval(cache[r["id"]])
    print(
        "cached",
        len(cache),
        "peak",
        mx.get_peak_memory() / 2**30,
        "rss",
        resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**30,
    )


def logits(ab, h, b):
    return b + mx.pad((h @ ab["A"]) @ ab["B"], [(0, 0), (0, 1)])


def loss(ab, h, b, y, offset, weight):
    pred = logits(ab, h, b)
    lp = b - mx.logsumexp(b, axis=-1, keepdims=True)
    lq = pred - mx.logsumexp(pred, axis=-1, keepdims=True)
    ce = nn.losses.cross_entropy(pred, y, reduction="none") + offset
    return mx.sum(weight * (ce + 2.0 * mx.sum(mx.exp(lp) * (lp - lq), axis=-1)))


step = mx.value_and_grad(loss)


def run(rows, epochs, tag):
    games = sorted(set(r["game"] for r in rows))
    groups = [
        [r["id"] for r in rows if r["game"] == g and r["split"] == "train"]
        for g in games
    ]
    assert all(groups)

    def scores(ab):
        vals = {g: [] for g in games}
        for r in rows:
            if r["split"] != "valid":
                continue
            h, b, y, off = cache[r["id"]]
            pred = logits(ab, h, b) if ab else b
            vals[r["game"]].append(
                (nn.losses.cross_entropy(pred, y, reduction="none") + off).mean().item()
            )
        return {g: statistics.mean(v) for g, v in vals.items()}

    baseline = scores(None)
    rng = random.Random(921)
    mx.random.seed(921)
    ab = dict(A=mx.random.normal((4096, 8)) * 0.012, B=mx.zeros((8, len(ids))))
    opt = Adam(learning_rate=0.00004)
    best = math.inf
    for e in range(1, epochs + 1):
        guard()
        # Cover every row once. Each game contributes the same total weight,
        # regardless of how many examples it has or how long their labels are.
        for group in groups:
            rng.shuffle(group)
        n = min(min(map(len, groups)), 16)
        for j in range(n):
            batch = [
                (idx, n / (len(group) * len(groups)))
                for group in groups
                for idx in group[j::n]
            ]
            tensors = [
                mx.concatenate(parts, axis=0)
                for parts in zip(*(cache[idx] for idx, _ in batch))
            ]
            weights = mx.concatenate(
                [
                    mx.full((len(cache[idx][0]),), mass / len(cache[idx][0]))
                    for idx, mass in batch
                ]
            )
            lv, grad = step(ab, *tensors, weights)
            ab = opt.apply_gradients(grad, ab)
            mx.eval(ab, opt.state)
            assert math.isfinite(lv.item())
        scores_e = scores(ab)
        ratios = {k: scores_e[k] / baseline[k] for k in games}
        metric = statistics.mean(ratios.values()) + max(0, max(ratios.values()) - 1)
        rec = dict(
            stage=tag,
            training=sum(map(len, groups)),
            counts=dict(zip(games, map(len, groups))),
            epoch=e,
            base=baseline,
            validation=scores_e,
            ratios=ratios,
            metric=metric,
            peak=mx.get_peak_memory() / 2**30,
            load=monitor.gateway_load(),
            time=time.time(),
        )
        print(tag, e, rec["training"], round(metric, 5), round(max(ratios.values()), 5))
        with open("history.jsonl", "a") as f:
            print(json.dumps(rec), file=f)
        if metric < best or e == epochs:
            full = mx.zeros((8, 248320))
            full[:, sel] = ab["B"]
            for key in (["best"] if metric < best else []) + (
                ["last"] if e == epochs else []
            ):
                mx.save_safetensors(
                    tag + "-" + key + ".safetensors",
                    dict(A=ab["A"], B=full),
                    metadata={"epoch": str(e)},
                )
            best = min(metric, best)


prepare(rows)
run(rows, 24, "mixed" if mixed else "button")
