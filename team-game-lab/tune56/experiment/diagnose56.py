"""Post-hoc diagnostics. Count steps with evidence. No changes to actions or training rewards."""

from pathlib import Path
import collections, json, sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import score56


def digest(rows):
    chosen = [r for r in rows if r["selected"]]
    far = [r for r in chosen if r["chosen_m"] >= 10]
    short = [r for r in chosen if r["chosen_m"] < 10]
    hits = [r for r in short if r["matched"] > 0]
    measured = [r for r in rows if r["move"] is not None]
    denied = [
        r for r in rows if r["action"] == "place" and r["receipt"] == "server_refused"
    ]
    prev = set()
    later = []
    for r in chosen:
        if r["chosen_m"] >= 10 and not r["matched"]:
            prev.add(r["selected"])
        if r["chosen_m"] < 10 and r["matched"] and r["selected"] in prev:
            later.append(r["step"])
    crafts = [r for r in rows if r["action"] == "craft" and r["product_delta"] > 0]
    adj = collections.Counter()
    for a, b in zip(rows, rows[1:]):
        if (
            a["receipt"]
            and a["receipt"] == b["receipt"]
            and a["action"] == b["action"]
            and a["item"] == b["item"]
            and not a["ok"]
            and not b["ok"]
        ):
            adj[a["receipt"]] += 1
    return dict(
        steps=len(rows),
        measured_horizontal=len(measured),
        below_tenth=sum(r["move"] < 0.1 for r in measured),
        urgent=sum(r["urgent"] for r in rows),
        far_steps=len(far),
        far_preflight=dict(collections.Counter(r["preflight"] for r in far)),
        far_targets=len({r["selected"] for r in far}),
        near_steps=len(short),
        near_positive=len(hits),
        near_first_seen_far=sum(r["first_m"] >= 10 for r in hits),
        near_after_failed_far=later,
        far_full_post=sum(r["free"] == 0 for r in far),
        adjacent_non_ok=dict(adj),
        place_denied=dict(collections.Counter(r["item"] for r in denied)),
        craft_success=[
            dict(step=r["step"], item=r["item"], tools_after=r["held_tools"])
            for r in crafts
        ],
        furnace_actions=sum(
            r["action"]
            in (
                "inspect",
                "smeltInput",
                "smeltFuel",
                "takeInput",
                "takeFuel",
                "takeOutput",
            )
            for r in rows
        ),
    )


def report(root):
    out = {}
    for name, d in zip("ABCD", ["results", "effects", "recovery", "context"]):
        base = root / d
        if not (base / "summary.json").exists():
            continue
        rows = score56.read(base / "steps.csv")
        marks = score56.read(base / "boundaries.csv")[::2]
        summary = json.loads((base / "summary.json").read_text())
        data = digest(rows)
        assert data["steps"] == summary["total"]["steps"]
        assert data["far_steps"] == summary["total"]["far_attempts"]
        assert (
            data["near_first_seen_far"]
            == summary["total"]["distant_first_but_close_pickup"]
        )
        assert len(data["craft_success"]) == summary["total"]["craft_gain"]
        cycles = [
            digest([r for r in rows if a["seconds"] <= r["seconds"] < b["seconds"]])
            for a, b in zip(marks, marks[1:])
        ]
        assert sum(x["steps"] for x in cycles) == data["steps"]
        out[name] = dict(total=data, cycles=cycles)
    return out


if __name__ == "__main__":
    root = (
        Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
    )
    print(json.dumps(report(root), sort_keys=True, ensure_ascii=False, indent=2))
