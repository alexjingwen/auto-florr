"""Recompute the selection decision and verify the exported adapter and live identifiers."""

from pathlib import Path
import json, hashlib, csv
from select4 import select


def check(root):
    def read(rel):
        return json.loads((root / rel).read_bytes())

    def digest(rel):
        return hashlib.sha256((root / rel).read_bytes()).hexdigest()

    base = digest("results/adapter.npz")
    assert base == read("results/model.json")["adapter_sha256"]
    decision = select(read("context/round4.json"))
    assert decision == read("context/selection.json")
    stage = decision["deploy"]
    current = read("context/model.json")
    sha = digest("context/candidate4.npz") if stage == "round4" else base
    assert stage == current["stage"] and sha == current["adapter_sha256"]
    for name in ["effects", "recovery", "context"]:
        if not (root / name / "summary.json").exists():
            continue
        p = read(name + "/active.json")
        assert p["sha"] == (sha if name == "context" else base)
        assert p["plans"] == p["confirmed"] + p["unverified"]
        assert p["plans"] == read(name + "/summary.json")["total"]["plans"]
        print(name, p["confirmed"], "/", p["plans"], "matches")
    with (root / "context/forks.csv").open() as f:
        rows = list(csv.DictReader(f))
    for i in range(1, 5):
        sub = "context" if i == 4 else "results"
        report = read(f"{sub}/round{i}.json")
        groups = {
            r["group"]
            for r in rows
            if r["round"] == str(i) and int(r["distinct"]) > 1 and r["split"] == "train"
        }
        assert sorted(groups) == sorted(report["groups"])
        assert len([r for r in report["metrics"] if r["name"].startswith("g")]) == 12
        for r in report["metrics"]:
            assert r["train"]["total"] == 85 and r["dev"]["total"] == 20
    for row in rows:
        if row["split"] == "dev":
            assert all(r["split"] == "dev" for r in rows if r["state"] == row["state"])
    summary = read("context/forks.json")
    for key in [
        "trajectories",
        "groups",
        "steps",
        "deaths",
        "far",
        "success",
        "train",
        "dev",
    ]:
        assert summary["all"][key] == sum(summary[str(i)][key] for i in range(1, 5))
    print("deployment", stage, sha[:12])


if __name__ == "__main__":
    check(Path(__file__).resolve().parents[1])
