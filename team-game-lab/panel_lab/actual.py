"""Fresh browser tasks with no access to the demonstrator or hidden labels."""

import sys, hashlib
from concurrent.futures import ThreadPoolExecutor
from env30 import guard, here, mx, root
import button_actor, run


def main(folder, model, split="test", mode="standard"):
    if mode not in ("wide", "standard"):
        raise ValueError(mode)
    import word_actor as policy

    expanded = model != "legacy"
    weights = (
        here / model
        if expanded
        else root / "training/visual_actions/glyph31.safetensors"
    )
    if "demo" in sys.modules or "demo2" in sys.modules:
        raise RuntimeError("demonstrator loaded")
    guard(True)
    print(hashlib.sha256(weights.read_bytes()).hexdigest())

    class Actor:
        def __init__(self):
            self.net = policy.load(weights, expanded=expanded, wide=mode == "wide")
            self.c = button_actor.Cursor()
            self.c.load_weights(str(root / "training/buttons226/cursor.safetensors"))
            self.c.eval()
            self.n = 0

        def __call__(self, im, marked, label, drag):
            if self.n % 8 == 0:
                guard()
            self.n += 1
            r, info = policy.action(
                self.net,
                self.c,
                im,
                marked,
                label,
                drag,
                threshold=0.995,
            )
            return dict(r or {"act": False}, diagnostics=info)

    if split == "test":
        games = [["harbor", 440, 33000]]
    elif split == "post":
        games = [["post", 440, 36000]]
    elif split == "orbit":
        games = [["orbit", 440, 35000]]
    elif split == "holdout":
        games = [
            [g, 110, 35101 + i] for i, g in enumerate(("harbor", "studio", "orbit"))
        ]
    elif split == "studio":
        games = [["studio", 440, 34000]]
    elif split == "fresh":
        games = [
            [g, 66, 34101 + i]
            for i, g in enumerate(
                ("forge", "fleet", "raid", "cabinet", "harbor", "studio")
            )
        ]
    elif split == "legacy":
        games = [
            [g, 60, 34201 + i]
            for i, g in enumerate(("clear", "gate", "dock", "echo", "festival"))
        ]
    elif split == "regression":
        games = [
            [g, 48, 33101 + i]
            for i, g in enumerate(("clear", "gate", "dock", "echo", "festival"))
        ]
    elif split == "executor":
        games = [
            [g, 44, 33201 + i]
            for i, g in enumerate(("forge", "fleet", "raid", "cabinet", "harbor"))
        ]
    else:
        raise ValueError(split)
    with ThreadPoolExecutor(max_workers=1) as pool:
        a = pool.submit(Actor).result()

        def step(*args):
            return pool.submit(a, *args).result()

        engine = here.parents[1] / "AutoPlay/ego/adaptive.mjs"
        if not engine.exists():
            engine = here.parent / "ego/adaptive.mjs"
        run.run(
            folder,
            games,
            step,
            engine.as_uri()
            if split in ("executor", "fresh", "holdout", "post")
            else None,
        )
    print("MLX peak", round(mx.get_peak_memory() / 2**30, 3))


if __name__ == "__main__":
    main(*sys.argv[1:])
