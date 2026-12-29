"""Fresh browser sessions use only the trained policy. No demonstration calls."""

import hashlib
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import play
from link_model import Actor, goal


def check():
    if "chess_demo" in sys.modules:
        raise RuntimeError("Demonstrator loaded")


def test(folder, model, which):
    check()
    with ThreadPoolExecutor(max_workers=1) as pool:
        actor = pool.submit(Actor, str(Path(model).resolve())).result()

        def step(im, marked, text):
            check()
            instruction = text if "吃" in text else goal(text)
            return pool.submit(actor, im, marked, instruction).result()

        if which in ("chess", "ground"):
            games = [["chess", 80, 440, how] for how in ("drag", "click")]
        elif which in ("check", "ground_check"):
            games = [["chess", 6, 389, how] for how in ("drag", "click")]
        elif which == "line":
            import json

            games = [
                ["chess", len(json.loads(Path("board/line.json").read_text())), 0, how]
                for how in ("drag", "click")
            ]
        elif which == "games":
            games = [
                ["target", 16, 831],
                ["star", 10, 831],
                ["orchard", 10, 831],
                ["switch", 14, 831],
                ["dock", 8, 831],
                ["harbor", 8, 831],
                ["mine", 10, 831],
                ["star", 4, 890],
                ["switch", 4, 890],
            ]
        else:
            raise ValueError(which)
        print(
            "model digest",
            hashlib.sha256(Path(model).read_bytes()).hexdigest(),
            flush=True,
        )
        play.run(
            folder, games, step, ground=which.startswith("ground"), line=which == "line"
        )
        check()


if __name__ == "__main__":
    test(*sys.argv[1:])
