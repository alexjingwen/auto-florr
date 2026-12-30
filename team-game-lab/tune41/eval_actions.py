from pathlib import Path
import sys, json, time
from collections import Counter

base = Path(__file__).resolve().parent
lab = base.parent / "reward34"
if not lab.exists():
    lab = base.parent / "reward_lab"
sys.path.insert(0, str(lab))
from predict34 import Decoder, mx
from regions import region_for
from reward import reward, outcome

D = Decoder(["base"])
for name in ["conservative41", "active41"]:
    D.adapters[name] = mx.load(str(base / (name + ".safetensors")))
rows = [
    r for r in json.loads((lab / "manifest.json").read_text()) if r["split"] == "valid"
]
scores = {tag: Counter() for tag in D.adapters}
with open(base / "decoded.jsonl", "w") as f:
    for i, r in enumerate(rows):
        out = D.run(r["frame"], r["goal"])
        for tag, raw in out.items():
            value = reward(r["action"], raw, region=region_for(r))
            scores[tag][
                ("correct" if r["active"] else "wait")
                if value == 1
                else (
                    "misfire"
                    if not r["active"]
                    else "idle"
                    if outcome(value,raw) == "idle"
                    else "invalid"
                    if value == -2
                    else "wrong"
                )
            ] += 1
        print(
            json.dumps(dict(id=i, results=out), ensure_ascii=False), file=f, flush=True
        )
        if i % 20 == 0:
            print(i, scores, flush=True)
print(len(rows), scores, flush=True)
