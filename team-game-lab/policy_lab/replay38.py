"""在隔离画布中执行，和原始预测核对。完全一致的动作共用回执。"""

import sys, json
from data38 import root, read
import lab36, replay34, replay37
from policies38 import TAGS
from judge import decode


def packets(path, tags, uid):
    for row in read(path):
        if row["id"] == uid:
            return {k: decode(row["raw"][k]) for k in tags}
    return {}


def setup(which):
    d = root(which)
    lab36.DATA = d
    lab36.FRAMES = d / "frames"
    lab36.SWAP = False
    replay34.HERE = d
    replay34.LAB = lab36.arena()
    replay34.commands = packets
    replay37.D = d
    script = replay37.driver()
    marker = "still(commands.rl_cold)||still(commands.ref_cold)"
    assert marker in script
    return script.replace(marker, "still(commands.grpo)")


def run(which):
    assert which in ("blind", "dev")
    d = root(which)
    (d / "replay.mjs").write_text(setup(which))
    cases = json.loads((d / "cases.json").read_text())
    replay34.run("predictions", TAGS, False, cases)


if __name__ == "__main__":
    run(sys.argv[1])
