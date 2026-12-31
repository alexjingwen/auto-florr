import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
from qwen53 import post
import os, numpy as np


def head():
    sys.path.insert(0, str(Path.home() / "llama.cpp/gguf-py"))
    import gguf

    for f in Path(
        os.environ.get("QWEN_GGUF", Path.home() / "models/qwen4-35b-a3b")
    ).glob("Qwen4*gguf"):
        for t in gguf.GGUFReader(f).tensors:
            if t.name == "output.weight":
                ids = [
                    post("tokenize", dict(content=c, add_special=False))["tokens"]
                    for c in "ABCD"
                ]
                assert ids == [[32], [33], [34], [35]]
                w = gguf.dequantize(t.data[32:36], t.tensor_type)
                np.save("head.npy", w)
                return w


def render(system, user):
    return post(
        "apply-template",
        dict(
            messages=[
                dict(role="system", content=system),
                dict(role="user", content=user),
            ],
            chat_template_kwargs=dict(enable_thinking=False),
        ),
    )["prompt"]


def emb(prompt):
    os.environ["QWEN_LAB_PORT"] = "11454"
    x = post("embeddings", dict(content=prompt, embd_normalize=-1))[0]["embedding"][-1]
    return np.array(x, np.float32)


if __name__ == "__main__":
    os.environ["QWEN_LAB_PORT"] = "11454"
    if head() is None:
        raise ValueError("Qwen GGUF output.weight missing")
