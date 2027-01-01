"""One independent half-cycle probe per planner. No controller intervention."""

from pathlib import Path
import json
import os
import runpy
import sys
import threading
import flash59
import think59


def run(arm):
    os.umask(0o077)
    assert arm in ("35", "flash")
    name = "c" + arm
    script = "bench59.py"
    sys.argv = [script, arm, name, "12000"]
    if arm == "35":
        os.environ.pop("REFERENCE59", None)
        runpy.run_path(script, run_name="__main__")
    else:
        os.environ["REFERENCE59"] = "c35"
        server = flash59.Server(name)
        thread = threading.Thread(target=server.loop, daemon=True)
        thread.start()
        think59.ask = server.request
        try:
            server.wait()
            runpy.run_path(script, run_name="__main__")
        finally:
            server.done.set()
            thread.join(timeout=15)
    out = Path("runs") / name
    m = json.loads((out / "done.json").read_text())
    assert m["goal"] == 12000 and m["span"] >= m["goal"]


if __name__ == "__main__":
    run(sys.argv[1])
