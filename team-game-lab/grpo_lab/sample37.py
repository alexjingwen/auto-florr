"""相同视觉前缀，按组并行生成 Lumine2 的原生动作。"""

import time
import json
import hashlib
from env37 import ARTIFACTS, REFERENCE, guard
import predict34
from predict34 import engine, prepare_inputs, mx


class Policy(predict34.Decoder):
    def __init__(self):
        predict34.HERE = ARTIFACTS
        digest = hashlib.sha256(
            (ARTIFACTS / (REFERENCE + ".safetensors")).read_bytes()
        ).hexdigest()
        assert (
            digest
            == json.loads((ARTIFACTS / "round35/selection.json").read_text())["hashes"][
                REFERENCE
            ]
        )
        super().__init__([REFERENCE])
        self.adapter = self.adapters[REFERENCE]

    def context(self, frame, goal):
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
        return out.hidden_states[-1][:, -1, :], cache, emb.rope_deltas

    def sample(self, frame, goal, temps, seed, *, paired_delta=None):
        guard()
        mx.random.seed(seed)
        h, cache, rope = self.context(frame, goal)
        batch = len(temps)
        if batch > 1:
            nc = self.lm.make_cache()
            for c, src in zip(nc, cache):
                c.state = [mx.repeat(x, batch, axis=0) for x in src.state]
            cache = nc
            h = mx.repeat(h, batch, axis=0)
            if rope is not None:
                rope = mx.repeat(rope, batch, axis=0)
        t = mx.array(temps, dtype=mx.float32)[:, None]
        done = [False] * batch
        ids = [[] for _ in temps]
        trace = []
        for j in range(48):
            z = self.head(h)
            a = self.adapter
            z = (z + ((h @ a["A"]) @ a["B"]).astype(z.dtype)).astype(mx.float32)
            if paired_delta is None:
                sampled = mx.random.categorical(z / mx.where(t > 0, t, 1.0))
            else:
                # 不截断原生词表。只给后半批在训练过的列上加增量。
                ab, cols = paired_delta
                n = batch // 2
                assert len(temps) == 2 * n and temps[:n] == temps[n:]
                delta = (h[n:].astype(mx.float32) @ ab["A"]) @ ab["B"]
                z[n:, cols] = z[n:, cols] + delta
                noise = mx.random.gumbel((n, z.shape[-1]))
                sampled = mx.argmax(
                    z / mx.where(t > 0, t, 1.0) + mx.concatenate([noise, noise]),
                    axis=-1,
                )
            choice = mx.where(t[:, 0] > 0, sampled, mx.argmax(z, axis=-1))
            tokens = choice.tolist()
            for i, k in enumerate(tokens):
                if not done[i]:
                    if k in self.eos:
                        done[i] = True
                    else:
                        ids[i].append(k)
            if all(done) or j == 47:
                break
            out = self.lm(
                choice[:, None],
                cache=cache,
                rope_deltas=rope,
                skip_logits=True,
                return_hidden=True,
            )
            h = out.hidden_states[-1][:, -1, :]
        return [
            self.p.tokenizer.decode(seq, skip_special_tokens=False) for seq in ids
        ], trace


if __name__ == "__main__":
    cases = json.loads((ARTIFACTS / "round35/dev.json").read_text())
    m = Policy()
    for r in cases[:4]:
        t = time.monotonic()
        out, _ = m.sample(
            ARTIFACTS / "round35" / (str(r["scenario"]["seed"]) + ".png"),
            r["scenario"]["goal"],
            [0.0, 0.65, 0.85, 1.0, 1.1, 1.2, 1.35, 1.5],
            370002,
        )
        print(
            r["scenario"]["scene"],
            round(time.monotonic() - t, 3),
            round(mx.get_peak_memory() / 2**30, 3),
        )
        print(
            [
                x.replace("<|action_sep|>", "|")
                .replace("<|action_start|>", "")
                .replace("<|action_end|>", "")[:60]
                for x in out
            ]
        )
