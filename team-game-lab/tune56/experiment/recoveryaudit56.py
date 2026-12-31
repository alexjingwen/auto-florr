"""Summarize paired survival replica steps; exclude any displacement attributable to respawn."""

from pathlib import Path
import json

pairs = []
for f in sorted(Path("recovery_data").glob("pair*.json")):
    r = json.loads(f.read_text())
    assert len(r["arms"]) == 2
    assert sorted(a["policy"] for a in r["arms"]) == ["effects", "recovery"]
    assert len(r["arms"][0]["steps"]) == len(r["arms"][1]["steps"])
    for arm in r["arms"]:
        s = arm["steps"]
        arm["metrics"] = dict(
            deaths=sum(p["deaths"] for p in s),
            clear=sum(p["kind"] == "clear" and p["ok"] for p in s),
            peak=max((p["net"] for p in s if p["net"] is not None), default=None),
            net=s[-1]["net"],
            far=sum(p["far"] for p in s),
            confirmed=sum(p["confirmed"] for p in s),
        )
    pairs.append(r)
Path("results/obstacles.json").write_text(
    json.dumps(pairs, ensure_ascii=False, indent=2) + "\n"
)
