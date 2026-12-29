"""注册项目路径，推理和评估的输出与旧轮次分开。"""

import sys
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
G = HERE.parent / "grpo_lab"
if not G.is_dir():
    G = HERE.parent / "grpo37"
sys.path[:0] = [str(HERE), str(G)]
from env37 import (
    SOURCE as SOURCE,
    ARTIFACTS as ARTIFACTS,
    REWARD as REWARD,
    guard as guard,
    LAB as LAB,
)

os.umask(0o077)
D = HERE / "run"
D.mkdir(exist_ok=True)
