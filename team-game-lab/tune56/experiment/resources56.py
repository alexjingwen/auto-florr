from compact_act_server import gateway_load
import time, os, json, re, subprocess, shutil
from pathlib import Path

pid = Path("emb.pid").read_text().strip()


def read(*cmd):
    return subprocess.check_output(cmd, text=True, timeout=6)


def current():
    vm = read("vm_stat")
    unit = int(re.search(r"page size of (\d+)", vm)[1])
    wired = int(re.search(r"Pages wired down:\s+(\d+)", vm)[1]) * unit
    sw = read("sysctl", "vm.swapusage")
    val = re.search(r"used\s*=\s*([\d.]+)([KMG])", sw)
    return dict(
        t=time.time(),
        load=gateway_load(),
        pressure=int(read("sysctl", "-n", "kern.memorystatus_vm_pressure_level")),
        wired=round(wired / 2**30, 2),
        swap=round(float(val[1]) * {"K": 1 / 1024, "M": 1, "G": 1024}[val[2]], 2),
        disk=round(shutil.disk_usage(Path.home()).free / 2**30, 2),
        replicas=len(list(Path(".").glob("trial-*"))),
    )


if __name__ == "__main__":
    with open("resource.jsonl", "a") as f:
        deadline = time.time() + 3 * 3600
        while time.time() < deadline and not Path("stop_meter").exists():
            try:
                print(json.dumps(current()), file=f, flush=True)
            except Exception as e:
                print(type(e).__name__, flush=True)
            time.sleep(20)
