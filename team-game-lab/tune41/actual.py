from pathlib import Path
import sys
from concurrent.futures import ThreadPoolExecutor

root = Path(__file__).resolve().parent
lab = root.parent / "link29"
if not lab.exists():
    lab = root.parent / "visual_actions"
sys.path.insert(0, str(lab))
import play
from link_model import Actor, goal

with ThreadPoolExecutor(max_workers=1) as pool:
    model = pool.submit(Actor, str(root / "offset.safetensors")).result()

    def policy(im, marked, text):
        assert "chess_demo" not in sys.modules
        return pool.submit(
            model, im, marked, text if "吃" in text else goal(text)
        ).result()

    play.run(
        "tune41_games",
        [
            ["star", 10, 2941],
            ["orchard", 10, 2941],
            ["switch", 12, 2941],
            ["harbor", 8, 2941],
            ["dock", 8, 2941],
            ["target", 12, 2941],
            ["mine", 10, 2941],
            ["switch", 5, 2990],
            ["star", 5, 2990],
        ],
        policy=policy,
    )
    play.run(
        "tune41_chess",
        [["chess", 15, 451, m] for m in ["click", "drag"]],
        policy=policy,
    )
