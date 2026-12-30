"""Lumine2 low-rank output adaptation on confirmed actions and intentional waits."""

from pathlib import Path
import sys
import json

root = Path(__file__).resolve().parent
lab = root.parent / "reward34"
if not lab.is_dir():
    lab = root.parent / "reward_lab"
sys.path.insert(0, str(lab))
import train34 as t

t.mx.set_cache_limit(180 * 2**20)
t.mx.set_memory_limit(7 * 2**30)
t.guard(True)
rows = json.loads((lab / "manifest.json").read_text())
print("samples", t.Counter((r["split"], r["active"]) for r in rows), flush=True)
data = t.prepare(rows)
t.HERE = root
for name, penalty, waits in [("conservative41", 0.14, 2.0), ("active41", 0.32, 1.25)]:
    t.fit(rows, *data, name, penalty, 18, 0.00016, wait_mass=waits)
