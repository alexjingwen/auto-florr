from common import *


class Prefix:
    def __init__(self, m, p):
        self.m, self.p = m, p
        a, b = [
            p.tokenizer.encode(prompt(s), add_special_tokens=False)
            for s in ("one", "你好")
        ]
        self.n = next(i for i, (x, y) in enumerate(zip(a, b)) if x != y) - 3
        assert self.n > 300
        self.tokens = a[: self.n]
        self.cache = m.language_model.make_cache()
        m.language_model(mx.array([self.tokens]), cache=self.cache, skip_logits=True)
        mx.eval([c.state for c in self.cache])

    def run(self, r):
        m, p = self.m, self.p
        raw = r["action"] + "<|im_end|>"
        ids = p.tokenizer.encode(raw, add_special_tokens=False)
        inp = prepare_inputs(
            p,
            images=[image(r["frame"])],
            prompts=[prompt(r["goal"]) + raw],
            image_token_index=m.config.image_token_index,
            add_special_tokens=False,
        )
        inp["mask"] = inp.pop("attention_mask", None)
        full = inp["input_ids"]
        assert (
            full[0, : self.n].tolist() == self.tokens
            and full[0, -len(ids) :].tolist() == ids
        )
        emb = m.get_input_embeddings(**inp)
        cache = m.language_model.make_cache()
        for c, src_cache in zip(cache, self.cache):
            c.state = [mx.array(x) for x in src_cache.state]
        out = m.language_model(
            full[:, self.n :],
            inputs_embeds=emb.inputs_embeds[:, self.n :, :],
            position_ids=emb.position_ids[..., self.n :],
            cache=cache,
            skip_logits=True,
            return_hidden=True,
        )
        h = out.hidden_states[-1][0, -len(ids) - 1 : -1, :]
        mx.eval(h)
        return h, mx.array(ids)
