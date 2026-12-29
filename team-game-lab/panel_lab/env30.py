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

# Use the version under test even when the running app has an older copy.
source = here.parents[1] / "AutoPlay"
if not (source / "word_actor.py").is_file():
    source = here.parent
sys.path.insert(0, str(source))
# Some sibling labs also provide fit.py and run.py.
sys.path.insert(0, str(here))
