from pathlib import Path
import os, time, json
import mlx.core as mx, mlx.nn as nn
from mlx_vlm import load, generate
from mlx_vlm.utils import prepare_inputs
from mini_demo import default_prompt, parse_action
from PIL import Image

ROOT = Path.home() / ".dsh/team-game/lumine2"
mx.set_cache_limit(512 * 2**20)
mx.random.seed(2026)


def prompt(goal):
    return (
        "<|im_start|>system\n"
        + default_prompt(goal, "Instant")
        + "<|im_end|>\n<|im_start|>user\n<|vision_start|><|image_pad|><|vision_end|><|im_end|>\n<|im_start|>assistant\n"
    )


def image(f):
    im = Image.open(f).convert("RGB")
    im.thumbnail((768, 448))
    return im


def base():
    m, p = load(str(ROOT), lazy=True)
    lm = m.language_model
    for layer in lm.model.layers:
        nn.quantize(
            layer,
            bits=4,
            group_size=64,
            class_predicate=lambda k, l: (
                isinstance(l, nn.Linear) and l.weight.shape[-1] % 64 == 0
            ),
        )
        mx.eval(layer.parameters())
    lm.lm_head = nn.QuantizedLinear.from_linear(lm.lm_head, bits=8, group_size=64)
    m.eval()
    m.freeze()
    print("frozen", mx.get_active_memory() / 2**30, lm.lm_head.weight.shape)
    return m, p


def features(m, p, r):
    raw = r["action"] + "<|im_end|>"
    ids = p.tokenizer.encode(raw, add_special_tokens=False)
    inp = prepare_inputs(
        p,
        images=[image(r["frame"])],
        prompts=[prompt(r["goal"]) + raw],
        image_token_index=m.config.image_token_index,
        add_special_tokens=False,
    )
    assert inp["input_ids"][0, -len(ids) :].tolist() == ids
    inp["mask"] = inp.pop("attention_mask", None)
    out = m(**inp, return_hidden=True, skip_logits=True)
    h = out.hidden_states[-1][0, -len(ids) - 1 : -1, :]
    mx.eval(h)
    return h, mx.array(ids)


class FastHead(nn.Module):
    def __init__(self, head, ab=None):
        super().__init__()
        self.head = head
        self.ab = ab

    def __call__(self, x):
        x = x[:, -1:, :]
        out = self.head(x)
        if self.ab:
            out = out + ((x @ self.ab["A"]) @ self.ab["B"]).astype(out.dtype)
        return out


def infer(m, p, frame, goal):
    t = time.monotonic()
    out = generate(
        m,
        p,
        prompt(goal),
        [image(frame)],
        temperature=0.0,
        max_tokens=48,
        verbose=False,
    )
    try:
        a = parse_action(out.text)
    except ValueError:
        a = None
    return dict(raw=out.text, action=a, sec=round(time.monotonic() - t, 3))
