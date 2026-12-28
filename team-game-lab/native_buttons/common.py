from pathlib import Path
import sys, os, hashlib, random, json, time
from collections import Counter

os.chdir(Path(__file__).parent)
root = Path.home() / ".dsh/team-game"
sys.path[:0] = [
    str(Path(__file__).resolve().parents[1]),
    str(root / "app"),
    str(root / "lumine2"),
]
from engine import *
import engine, compact_act_server as monitor

engine.ROOT = root / "lumine2"
mx.set_cache_limit(200 * 2**20)
mx.set_memory_limit(13 * 2**30)
import shutil, resource


def guard(load=False):
    for _ in range(300):
        if (
            shutil.disk_usage(".").free < 95 * 2**30
            or mx.get_peak_memory() > 13 * 2**30
            or resource.getrusage(resource.RUSAGE_SELF).ru_maxrss > 19 * 2**30
        ):
            raise RuntimeError("budget")
        if Path("STOP").exists():
            raise RuntimeError("stopped")
        reason = monitor.resource_issue(loading=load)
        if not reason:
            return
        if _ % 10 == 0:
            print("waiting", reason)
        mx.clear_cache()
        time.sleep(3)
    raise RuntimeError("pressure")


def init():
    guard(True)
    return base()


def fp(r):
    key = (
        hashlib.sha256((r["frame"] + r["goal"] + r["action"]).encode()).hexdigest()
        + ".safetensors"
    )
    Path("features").mkdir(exist_ok=True)
    return Path("features") / key
