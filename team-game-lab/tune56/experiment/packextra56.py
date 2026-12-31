from pathlib import Path
import json, sys, collections, csv, hashlib, os


def stats(rows):
    if not rows:
        return {}
    return dict(
        samples=len(rows),
        seconds=round(rows[-1]["t"] - rows[0]["t"], 1),
        peak_load=max(x["load"] for x in rows),
        pressure_levels=sorted(set(x["pressure"] for x in rows)),
        peak_wired_gib=max(x["wired"] for x in rows),
        swap_start_mib=rows[0]["swap"],
        swap_end_mib=rows[-1]["swap"],
        swap_peak_mib=max(x["swap"] for x in rows),
        min_disk_gib=min(x["disk"] for x in rows),
        max_replicas=max(x["replicas"] for x in rows),
    )


def put(name, data):
    Path("results", name + ".json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    )


def pack():
    rows = [
        json.loads(line)
        for line in Path("resource.jsonl").read_text().splitlines()
        if line.startswith("{")
    ]
    limits = [0, 0]
    if Path("started").exists() and Path("results/boundaries.csv").exists():
        import track
        from extract56 import boundary

        rr = track.read()
        marks = track.boundaries(rr)
        if len(marks) >= 4:
            limits = [boundary(rr[i - 1], rr[i], 0) for i in [marks[0], marks[3]]]
    old = float(Path("last_model").read_text()) if Path("last_model").exists() else 0
    put(
        "memory",
        dict(
            all=stats(rows),
            training_tail=stats([r for r in rows if r["t"] < old]),
            live=stats([r for r in rows if limits[0] <= r["t"] < limits[1]]),
        ),
    )
    for folder in ("heldout", "heldout3"):
        pairs = [
            json.loads(f.read_text()) for f in sorted(Path(folder).glob("pair-*.json"))
        ]
        if pairs:
            assert len({r["digest"] for r in pairs}) == len(pairs)
            report = {}
            for k in ("baseline", "trained"):
                v = [arm for r in pairs for arm in r["rows"] if arm["group"] == k]
                assert len(v) == len(pairs) * 2
                report[k] = {
                    x: round(sum(s[x] for s in v), 5)
                    for x in ("deaths", "gain", "confirmed", "far", "stagnant", "score")
                }
                report[k]["mean_return"] = round(report[k]["score"] / len(v), 6)
                report[k]["n"] = len(v)
            report["same_choice"] = sum(
                len(set(a["label"] for a in x["rows"])) == 1 for x in pairs
            )
            report["pairs"] = pairs
            put("paired3" if folder == "heldout3" else "paired", report)
    if Path("round2/adapter.npz").exists():
        put(
            "model",
            dict(
                adapter_sha256=hashlib.sha256(
                    Path("round3/adapter.npz").read_bytes()
                ).hexdigest(),
                trunk="Qwen4-35B-A3B-UD-Q4_K_XL",
                rank=8,
                scale=0.02,
                parameters="output.weight",
                shape=[248320, 2048],
            ),
        )


if __name__ == "__main__":
    pack()
