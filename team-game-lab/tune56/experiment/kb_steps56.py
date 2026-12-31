"""Export strategy-node IDs only. Run locally in the log recorder's directory."""

from pathlib import Path
import csv, track, json, re


def write(dest):
    rr = track.read()
    a = track.boundaries(rr)
    assert len(a) >= 4
    with (dest / "nodes.csv").open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["step", "node_ids"])
        for i, r in enumerate(rr[a[0] : a[3]], 1):
            if r.get("plannerSeconds") is None or r["roles"]["A"].get("urgent"):
                continue
            ids = r.get("strategyNodes") or []
            assert all(re.fullmatch(r"n\d+\.\d+", k) for k in ids)
            writer.writerow([i, " ".join(ids)])


if __name__ == "__main__":
    write(Path("results"))
