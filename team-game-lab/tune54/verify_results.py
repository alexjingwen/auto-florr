"""Cross-check the exported public tables. No models, game server or inputs."""
import csv
import json
from pathlib import Path
from statistics import median

base = Path(__file__).parent / "results"


def read(name):
    with (base / (name + ".csv")).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream)), json.loads((base/(name+".json")).read_text())


live, totals = read("live")
for version, data in totals.items():
    group = [r for r in live if r["version"] == version]
    presented = [r for r in group if r["nodes"]]
    cited = [r for r in presented if r["cite"]]
    assert all(r["cite"] in r["nodes"].split() for r in cited)
    assert len(group) == data["n"]
    assert len(presented) == data["presented"]
    assert len(cited) == data["cited"]
    assert round(median(float(r["planner"]) for r in presented),2) == data["median"]
    assert sum(r["inputs"] == "0" for r in group) == data["zero"]
    assert sum(not r["inputs"].isdecimal() for r in group) == data["error"]
    assert sum(int(r["remote"]) for r in group) == data["remote"]
    assert sum(int(r["night"]) for r in group) == data["night"]
    assert sum(int(r["gain"]) for r in group) == data["gain"]

paired, stats = read("paired")
for name, data in stats.items():
    group = [r for r in paired if r["set"] + "-" + r["arm"] == name]
    assert len({r["frame"] for r in group}) == len(group) == data["n"]
    assert sum(r["node"] != "none" for r in group) == data["cites"]
    assert round(median(float(r["seconds"]) for r in group),2) == data["seconds"]

audit = json.loads((base/"audit.json").read_text())
for item in audit["hold"]:
    assert live[item["i"]]["fresh"] == "True"
    assert item["inputs"] == int(live[item["i"]]["inputs"])
assert sum(audit["newRaw"]["byNode"].values()) == audit["newRaw"]["count"]
print(f"OK {len(live)} live steps, {len(paired)} paired outputs, {len(audit['hold'])} fresh decisions")

with (base/"climb.csv").open(encoding="utf-8",newline="") as stream:
    more=list(csv.DictReader(stream))
assert len(more)==72
assert all(r["night"]=="0" for r in more)
ate=next(r for r in more if r["t"]=="23:32:42")
wait=next(r for r in more if r["t"]=="23:32:46")
assert (ate["food_before"],ate["food_after"])==("17","20")
assert ate["node"]==wait["node"]=="n12.0"
assert float(wait["hp_after"])>float(wait["hp_before"])
threshold=json.loads((base/"threshold.json").read_text())
assert len(threshold)==4 and all(x["applies"]==(x["points"]/2>=9) for x in threshold)
print("OK supplementary steps and threshold probes")
