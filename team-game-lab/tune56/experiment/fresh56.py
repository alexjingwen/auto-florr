"""Start vanilla survival worlds. Select training environments by pre-action opportunities only."""

import os, time, sys, json, shutil, subprocess
from pathlib import Path
from world56 import World, mc_controller
from compact_act_server import resource_issue

mc_controller.BRIDGE_JS = Path("src/mc_bridge.js").resolve()
for i in range(int(sys.argv[2]) if len(sys.argv) > 2 else 0, int(sys.argv[1])):
    path = Path("seeds") / ("fresh-%02d" % i)
    if path.exists():
        continue
    while resource_issue(loading=True):
        time.sleep(10)
    try:
        with World(path, 8, True) as w:
            # Persist the new player's actual spawn before taking a copy.
            w.bot.stop()
            w.bot = None
            time.sleep(0.7)
            w.save()
            a = w.start
            opts = [
                (
                    o.get("name"),
                    o.get("distance"),
                    (o.get("pathCheck") or {}).get("status"),
                )
                for o in a["options"]
                if o["kind"] == "gather" and o["name"].endswith(("_log", "_stem"))
            ]
            print(i, a["health"], a["food"], opts, flush=True)
            if any(d >= 10 for _, d, _ in opts):
                subprocess.run(["cp", "-cR", w.dir / "world", path], check=True)
    except Exception as e:
        print("FAILED", i, type(e).__name__, str(e)[:110], flush=True)
