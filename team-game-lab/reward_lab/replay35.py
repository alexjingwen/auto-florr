"""只执行已经锁定的模型在新测试帧上的原始输出。"""

import json, sys, hashlib
from rank35 import D, HERE
from replay34 import run


def replay(check_only=False):
    lock = json.loads((D / "selection.json").read_text())
    spec = json.loads((D / "blind35.lock.json").read_text())
    cases = json.loads((D / "test.json").read_text())
    if lock["tags"] != spec["models"] or spec["weights"] != lock["hashes"]:
        raise ValueError("model set changed")
    if spec["inputs"] != [[c["id"], c["digest"], c["scenario"]["goal"]] for c in cases]:
        raise ValueError("inputs changed")
    for t, d in lock["hashes"].items():
        if hashlib.sha256((HERE / (t + ".safetensors")).read_bytes()).hexdigest() != d:
            raise ValueError("checkpoint changed")
    run("blind35", lock["tags"], check_only, cases)


if __name__ == "__main__":
    replay("--check-only" in sys.argv)
