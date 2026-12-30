"""相同视觉输入下并排贪心解码。共享冻结主干，动作第一次分歧时复制缓存。"""

import argparse, fcntl, hashlib, json, os, time, zipfile
from collections import Counter
from pathlib import Path
from paths34 import HERE, ROOT, SOURCE, guard
from regions import region_for
from reward import reward
from mlx_vlm.utils import prepare_inputs
import mlx.core as mx
import engine
from fast import Prefix


class Decoder:
    def __init__(self, tags):
        os.chdir(HERE)
        mx.set_memory_limit(13 * 2**30)
        mx.set_cache_limit(200 * 2**20)
        with (ROOT / "worker-locks/compact-load").open("a") as gate:
            fcntl.flock(gate, fcntl.LOCK_EX)
            guard(True)
            self.m, self.p = engine.base()
            self.lm = self.m.language_model
            self.prefix = Prefix(self.m, self.p)
        self.head = self.lm.lm_head
        self.adapters = {
            tag: mx.load(str(HERE / (tag + ".safetensors"))) if tag != "base" else None
            for tag in tags
        }
        self.eos = {
            self.p.tokenizer.convert_tokens_to_ids(t)
            for t in ["<|im_end|>", "<|endoftext|>"]
        }
        print("loaded", tags, self.eos, flush=True)

    def clone(self, cache):
        fresh = self.lm.make_cache()
        for c, src in zip(fresh, cache):
            c.state = [mx.array(x) for x in src.state]
        return fresh

    def run(self, frame, goal):
        guard()
        inp = prepare_inputs(
            self.p,
            images=[engine.image(frame)],
            prompts=[engine.prompt(goal)],
            image_token_index=self.m.config.image_token_index,
            add_special_tokens=False,
        )
        inp["mask"] = inp.pop("attention_mask", None)
        x = inp["input_ids"]
        emb = self.m.get_input_embeddings(**inp)
        n = self.prefix.n
        assert x[0, :n].tolist() == self.prefix.tokens
        cache = self.clone(self.prefix.cache)
        out = self.lm(
            x[:, n:],
            inputs_embeds=emb.inputs_embeds[:, n:, :],
            position_ids=emb.position_ids[..., n:],
            rope_deltas=emb.rope_deltas,
            cache=cache,
            skip_logits=True,
            return_hidden=True,
        )
        ans = {}

        def next_token(out, cache, tags, ids):
            h = out.hidden_states[-1][:, -1:, :]
            z = self.head(h)
            variants = []
            for tag in tags:
                ab = self.adapters[tag]
                pred = (
                    z if ab is None else z + ((h @ ab["A"]) @ ab["B"]).astype(z.dtype)
                )
                variants.append(mx.argmax(pred, axis=-1).reshape(1))
            branches = {}
            for tag, t in zip(tags, mx.concatenate(variants).tolist()):
                if t in self.eos or len(ids) >= 47:
                    ans[tag] = self.p.tokenizer.decode(
                        ids if t in self.eos else ids + [t], skip_special_tokens=False
                    )
                else:
                    branches.setdefault(t, []).append(tag)
            for i, (t, subset) in enumerate(branches.items()):
                state = cache if i + 1 == len(branches) else self.clone(cache)
                out2 = self.lm(
                    mx.array([[t]]),
                    cache=state,
                    rope_deltas=emb.rope_deltas,
                    skip_logits=True,
                    return_hidden=True,
                )
                next_token(out2, state, subset, ids + [t])

        next_token(out, cache, list(self.adapters), [])
        return ans


def dev_cases():
    rows = json.loads((HERE / "manifest.json").read_text())
    counts = Counter()
    for r in rows:
        if r["split"] != "valid":
            continue
        k = (r["group"], r["active"])
        counts[k] += 1
        if counts[k] <= (12 if r["group"] == "instruction" and r["active"] else 6):
            yield r


def test_cases():
    with zipfile.ZipFile(SOURCE / "scope33/snapshot/inputs.zip") as archive:
        dest = HERE / "test_inputs"
        dest.mkdir(exist_ok=True)
        for r in map(json.loads, archive.open("model_inputs.jsonl")):
            pixels = archive.read(r["image"])
            assert hashlib.sha256(pixels).hexdigest() == Path(r["image"]).stem
            f = dest / Path(r["image"]).name
            f.write_bytes(pixels)
            yield dict(id=r["id"], frame=str(f), goal=r["goal"])


def run(name, tags, dev):
    os.umask(0o077)
    dest = HERE / (name + ".jsonl")
    done = (
        Counter((r["id"], r["tag"]) for r in map(json.loads, dest.open()))
        if dest.exists()
        else Counter()
    )
    cases = list(dev_cases() if dev else test_cases())
    decoder = Decoder(tags)
    counts = Counter()
    for i, r in enumerate(cases):
        if all(done[r["id"], k] for k in tags):
            continue
        t = time.monotonic()
        results = decoder.run(r["frame"], r["goal"])
        elapsed = time.monotonic() - t
        for tag, raw in results.items():
            if done[r["id"], tag]:
                continue
            record = dict(id=r["id"], tag=tag, raw=raw)
            if dev:
                val = reward(r["action"], raw, region=region_for(r))
                record.update(value=val, active=r["active"], group=r["group"])
                counts[tag, r["active"], val] += 1
            with dest.open("a") as f:
                print(json.dumps(record, ensure_ascii=False), file=f)
        if i % 5 == 0 or i + 1 == len(cases):
            print(
                "decoded",
                i + 1,
                len(cases),
                round(elapsed, 2),
                round(mx.get_peak_memory() / 2**30, 3),
                flush=True,
            )
            if dev and i == 0:
                print(results)
    if dev:
        print(counts)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("name")
    cli.add_argument("--tags", nargs="+", default=["base", "reward", "control"])
    cli.add_argument("--dev", action="store_true")
    args = cli.parse_args()
    assert args.name.isidentifier() and all(t.isidentifier() for t in args.tags)
    run(**vars(args))
