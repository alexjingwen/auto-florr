"""独立实验目录和内存检查。"""

import sys
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = HERE.parent / "research_lab"
if not LAB.is_dir():
    LAB = HERE.parent / "research36"
sys.path[:0] = [str(HERE), str(LAB)]
from lab36 import (
    ARTIFACTS as ARTIFACTS,
    REWARD as REWARD,
    SOURCE as SOURCE,
    guard as guard,
)

D = HERE / "run"
os.umask(0o077)
D.mkdir(exist_ok=True)
REFERENCE = "r35_x05"
