"""Fresh browser tasks with no access to the demonstrator or hidden labels."""

import sys, hashlib
from concurrent.futures import ThreadPoolExecutor
from env30 import guard, here, mx, root
import button_actor, run


def main(folder, model, split="test"):
    if model.startswith("old"):
        import glyph_actor as policy
    else:
        import word_actor as policy
    if "demo" in sys.modules or "demo2" in sys.modules:
        raise RuntimeError("demonstrator loaded")
    guard(True)
    print(hashlib.sha256((here / model).read_bytes()).hexdigest())

    class Actor:
        def __init__(self):
            self.net = policy.load(here / model)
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
        games = [
            [g, 96, 17021 + i] for i, g in enumerate(("clear", "gate", "dock", "echo"))
        ]
    elif split == "extended":
        games = [
            [g, 60, 18751 + i] for i, g in enumerate(("clear", "gate", "dock", "echo"))
        ]
    elif split == "transfer":
        games = [
            [g, 120, 20931 + i]
            for i, g in enumerate(("clear", "gate", "dock", "echo", "festival"))
        ]
    elif split == "final":
        games = [
            [g, 48, 22181 + i]
            for i, g in enumerate(("clear", "gate", "dock", "echo", "festival"))
        ]
    elif split == "check":
        games = [[g, 36, 9451 + i] for i, g in enumerate(("clear", "gate", "dock"))]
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
            engine.as_uri() if split in ("extended", "final") else None,
        )
    print("MLX peak", round(mx.get_peak_memory() / 2**30, 3))


if __name__ == "__main__":
    main(*sys.argv[1:])
