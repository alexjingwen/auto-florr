import os, time, gzip, shutil, subprocess
from pathlib import Path

src = Path(os.environ["S"]) / "world"
store = Path("seeds")
store.mkdir(exist_ok=True, mode=0o700)
for _ in range(90):
    fn = src / "data/minecraft/world_clocks.dat"
    a = fn.stat().st_mtime_ns
    dest = store / str(a)
    if not dest.exists() and time.time() - a / 1e9 > 4:
        raw = gzip.open(fn).read()
        tick = int.from_bytes(raw.split(b"total_ticks", 1)[1][:8], "big") % 24000
        tmp = store / ("snap" + str(a))
        subprocess.run(["cp", "-cR", src, tmp], check=True)
        if a == fn.stat().st_mtime_ns:
            tmp.rename(dest)
            print(dest, tick, time.ctime(), flush=True)
        else:
            shutil.rmtree(tmp)
    time.sleep(20)
