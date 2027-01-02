"""Check the published snapshot without the private worlds, model or host."""
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
import re
root = Path(__file__).resolve().parents[1]

def rows(name):
    with (root / name).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))

def main():
    sources = rows("method-records/sources.csv")
    assert len({r["file"] for r in sources}) == len(sources)
    for record in sources:
        path = (root / record["file"]).resolve()
        assert root in path.parents and path.is_file(), path
        data = path.read_bytes()
        assert hashlib.sha256(data).hexdigest() == record["sha256"], path
        unit = record["unit"]
        if unit == "rows_without_header":
            n = len(rows(record["file"]))
        elif unit == "top_level_entries":
            n = len(json.loads(data))
        else:
            n = len(data.decode().splitlines())
        assert int(record["count"]) == n, path
    ledger = (root / "EXPERIMENT_LEDGER.md").read_text()
    for link in re.findall(r'\]\(([^)]+)\)', ledger):
        if link.startswith("https://github.com/alexjingwen/auto-florr/blob/"):
            assert re.fullmatch(r"https://github\.com/alexjingwen/auto-florr/blob/[a-f0-9]{40}/team-game-lab/tune62/live\.md",link)
        else:
            assert (root / link).is_file(), link
    assert Counter(r["status"] for r in rows("tune43/results/auto.csv")) == dict(rejected=65, no_final_report=23)
    probes = rows("tune62/replay_trials.csv")
    assert len({(r["probe"], r["event"]) for r in probes}) == 85
    assert Counter(r["outcome"] for r in probes) == dict(keys=62, pointer=3, empty=20)
    runs = json.loads((root / "tune62/live_checks.json").read_bytes())
    assert [r["run"] for r in runs] == ["joy62"+s for s in "bcdefghij"]
    for r in runs:
        assert r["run"] in ledger
        assert sum(r["receipt_counts"].values()) == r["turns"] == r["episodes"][-1]["last_turn"]
        assert r["masks_by_time"].get("included", 0) == r["planner_with_mask"]
    assert runs[-1]["episodes"][1]["stationary"]["receipts"] == dict(applied=102, release_only=43, idle=7)
    assert str(runs[-1]["turns"]) in ledger and f'{runs[-1]["verified_events"]:,}' in ledger
    hands = json.loads((root / "tune62/hand_checks.json").read_bytes())
    assert hands["verified_events"] == 63108 and hands["turns"] == 1928
    assert hands["counts"]["eligible"] == 77 and hands["counts"]["explicit_claim"] == 43
    assert hands["counts"]["equip_selected"] == 0
    print(f"{len(sources)} source digests, ledger links, training statuses, replays and episode counts verified")

if __name__ == "__main__":
    main()
