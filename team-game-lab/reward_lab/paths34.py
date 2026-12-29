"""只读既有训练样本，测试集仅提供排除摘要。"""

import hashlib, os, sys, shutil, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
ROOT = Path.home() / ".dsh/team-game"
SOURCE = Path(os.environ.get("LUMINE_RUNS", LAB)).resolve()
APP = LAB if (LAB / "team_vision.py").is_file() else LAB.parent / "AutoPlay"
ENGINE = APP / "native_buttons"
if not ENGINE.exists():
    ENGINE = LAB / "prompts/publish/team-game-lab/native_buttons"
sys.path[:0] = [str(APP), str(ENGINE), str(ROOT / "lumine2")]
from compact_act_server import resource_issue


def guard(load=False):
    for i in range(120):
        if (HERE / "STOP").exists() or shutil.disk_usage(HERE).free < 95 * 2**30:
            raise RuntimeError("stop or disk budget")
        issue = resource_issue(loading=load)
        if not issue:
            return
        if not i % 10:
            print("waiting", issue, flush=True)
        time.sleep(3)
    raise RuntimeError("resource pressure")


def feature(r):
    key = (
        hashlib.sha256((r["frame"] + r["goal"] + r["action"]).encode()).hexdigest()
        + ".safetensors"
    )
    for d in [
        SOURCE / "native28",
        SOURCE / "scale28",
        SOURCE / "real28",
        ROOT / "training/autoresearch/ongoing",
        HERE,
    ]:
        f = d / "features" / key
        if f.is_file():
            return f
    return HERE / "features" / key
