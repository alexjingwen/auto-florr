"""对照旧 Cursor 与新 Cursor。读字、模拟器与回执规则保持相同。"""

import importlib.util
import json
import os
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from lab36 import DATA, HERE, SOURCE, guard

# 下列项目模块依赖 lab36 初始化的路径。
from paths34 import APP

from decisions36 import OLD, model, word_actor

GAMES = (
    "clear",
    "gate",
    "dock",
    "echo",
    "festival",
    "forge",
    "fleet",
    "raid",
    "cabinet",
    "harbor",
    "studio",
    "orbit",
    "post",
)
LAB = HERE.parent / "panel_lab"
if not LAB.exists():
    LAB = HERE.parent / "link32"
DEST = DATA / "multi"


def load_arena():
    sys.path.insert(0, str(LAB))
    spec = importlib.util.spec_from_file_location("panel_driver", LAB / "run.py")
    driver = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(driver)
    DEST.mkdir(exist_ok=True)
    for name in (
        "browser.mjs",
        "panels.html",
        "harbor.html",
        "studio.html",
        "orbit.html",
        "post.html",
    ):
        shutil.copyfile(LAB / name, DEST / name)
    driver.base = DEST
    return driver


class Actor:
    def __init__(self, version):
        self.version = version
        self.cursor = model(
            OLD if version in ("before", "oldtest") else HERE / "cursor36.safetensors"
        )
        self.reader = word_actor.load(
            SOURCE / "link32/glyph32.safetensors", expanded=True, wide=True
        )
        self.n = 0

    def __call__(self, im, marked, label, drag):
        self.n += 1
        if self.n % 8 == 1:
            guard()
        if self.version in ("isolated", "test", "verify", "sparse", "dense"):
            import isolate36

            r, info = isolate36.action(
                self.reader, self.cursor, im, marked, label, drag
            )
            if (
                self.version in ("verify", "sparse", "dense")
                and not drag
                and info["reason"] in ("low_word_confidence", "unknown_label")
            ):
                from assist36 import fallback

                r, info = fallback(
                    self.cursor, im, marked, label, dense=self.version == "dense"
                )
        else:
            r, info = word_actor.action(
                self.reader, self.cursor, im, marked, label, drag, threshold=0.995
            )
        return dict(r or {"act": False}, diagnostics=info)


def groups(version):
    if version in ("sparse", "dense"):
        return [["harbor", 44, 38101]]
    seed = 36801 if version in ("test", "oldtest", "verify") else 36201
    return [[g, 24 if j < 5 else 22, seed + j] for j, g in enumerate(GAMES)]


def play(versions):
    driver = load_arena()
    for version in versions:
        assert version in (
            "before",
            "after",
            "isolated",
            "oldtest",
            "test",
            "verify",
            "sparse",
            "dense",
        )
        if (DEST / version).exists():
            raise FileExistsError(version)
        with ThreadPoolExecutor(max_workers=1) as pool:
            actor = pool.submit(Actor, version).result()

            def step(*args):
                return pool.submit(actor, *args).result()

            driver.run(
                version, groups(version), step, (APP / "ego/adaptive.mjs").as_uri()
            )


def summary(version):
    rows = [
        json.loads(line)
        for line in (DEST / version / "scores.jsonl").read_text().splitlines()
    ]
    assert [r["key"] for r in rows] == [
        f"{g}-{seed}-{i}" for g, n, seed in groups(version) for i in range(n)
    ]
    stats = {}
    for r in rows:
        result = (
            "hit"
            if r["hit"]
            else "bad"
            if r["sent"] or r["cmd"]["act"]
            else "wait"
            if r["negative"]
            else "idle"
        )
        for group in ("total", r["game"]):
            stats.setdefault(group, Counter())[result] += 1
    return stats


if __name__ == "__main__":
    os.umask(0o077)
    if len(sys.argv) > 1:
        play(sys.argv[1:])
    for tag in (
        "before",
        "after",
        "isolated",
        "oldtest",
        "test",
        "verify",
        "sparse",
        "dense",
    ):
        if (DEST / tag).exists():
            print(tag, summary(tag))
