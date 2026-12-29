from pathlib import Path
import sys, os

here = Path(__file__).resolve().parent
lab = here.parent / "buttons28"
if not lab.exists():
    lab = here.parent / "button_lab"
sys.path[:0] = [
    str(lab),
    str(here.parent),
    str(here.parents[1] / "AutoPlay"),
    str(Path.home() / ".dsh/team-game/app"),
]
from common import guard, mx, root

os.chdir(here)
__all__ = ["guard", "mx", "root", "here"]
