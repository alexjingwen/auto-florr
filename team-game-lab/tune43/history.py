"""Publish aggregate metrics only. Excludes prompts, images, identifiers and local paths."""

import os, json, csv
from pathlib import Path

TR = Path.home() / ".dsh/team-game/training"
SRC = Path(os.environ.get("LUMINE_RUNS", ".")).resolve()
OUT = Path(__file__).resolve().parent / "results"
OUT.mkdir(exist_ok=True)


def write(name, items):
    items = list(items)
    keys = list(dict.fromkeys(k for row in items for k in row))
    with (OUT / name).open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, keys, lineterminator="\n")
        w.writeheader()
        w.writerows(items)
    print(name, len(items))


def data(p):
    return json.loads(p.read_text()) if p.is_file() else {}


def csvrows(p):
    with p.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def profile():
    for row in csvrows(TR / "bench01/metrics.csv"):
        yield {
            k: row[k]
            for k in [
                "model",
                "frames",
                "invalid",
                "idle",
                "match",
                "direction",
                "exact",
                "median_sec",
                "peak_GiB",
            ]
        }


def runs():
    for path in sorted((TR / "autoresearch/ongoing/runs").glob("[0-9][0-9][0-9]")):
        rep = data(path / "report.json")
        fb = rep.get("feedback", {})
        cfg = (
            fb.get("params")
            or data(path / "manifest.json").get("cfg")
            or data(path / "proposal.json")
        )
        val = data(path / "validation.json")
        out = dict(
            run=path.name,
            status=rep.get("status", "no_final_report"),
            weights=int((path / "lora.safetensors").exists()),
            validated=int(bool(val)),
        )
        for k in ["rank", "lr", "kl", "epochs"]:
            if isinstance(cfg.get(k), (float, int)):
                out[k] = cfg[k]
        for g in ["coord", "lights", "mine", "mc", "target"]:
            out[g + "_ratio"] = val.get("ratios", {}).get(g)
            for i, arm in enumerate(["base", "candidate"]):
                out[g + "_" + arm + "_score"] = fb.get("scores", {}).get(g, {}).get(arm)
                tests = val.get("valid", {}).get(g)
                if tests:
                    out[g + "_" + arm + "_loss"] = tests[i]
        for arm, times in fb.get("latency", {}).items():
            out[arm + "_median_sec"], out[arm + "_max_sec"] = times
        out["mlx_gib"] = rep.get("resources", {}).get("mlx")
        yield out


def replay():
    for p in sorted((TR / "autoresearch/archive-replays-20261228").glob("replay-*")):
        match = data(p / "match.json")
        yield dict(
            run=p.name.split("-")[1],
            matched=match.get("matched"),
            total=match.get("total"),
            weights=int((p / "lora.safetensors").is_file()),
        )


def candidates():
    for i, r in enumerate(data(TR / "autoresearch/summary.json"), 1):
        for j, c in enumerate(r["trials"], 1):
            yield dict(
                round=i,
                trial=j,
                round_status=r["status"],
                **{k: c["config"].get(k) for k in ["rank", "lr", "epochs", "kl"]},
                mean=c["mean"],
                worst=c["worst"],
                **{k + "_ratio": v for k, v in c["relative_ce"].items()},
            )


def sweep():
    for p in sorted((SRC / "reward34").glob("r35*.safetensors")):
        with p.open("rb") as f:
            cfg = json.loads(
                json.loads(f.read(int.from_bytes(f.read(8), "little")))["__metadata__"][
                    "config"
                ]
            )
        a, b, c = cfg["cost"]
        yield dict(
            tag=p.stem,
            seed=cfg["seed"],
            idle_price=a,
            wrong_price=b,
            false_price=c,
            epoch=cfg["epoch"],
            train=cfg["train"],
            metric=cfg["metric"],
            peak_gib=cfg["peak"],
            **cfg["dev"],
        )


def tables():
    for p in sorted((SRC / "reward34/round35").glob("*.csv")):
        for row in csvrows(p):
            assert set(row) == set(
                "tag idle_price wrong_price false_price hit wait idle wrong invalid false n utility".split()
            )
            yield dict(stage=p.stem, **row)


def earlier():
    for name, r in data(SRC / "scale28/results.json").items():
        yield dict(tag=name, **r)


def records():
    lab = OUT.parents[1]
    sources = sorted(
        p
        for p in lab.glob("*/*.md")
        if p.parent.name.endswith("_lab")
        or p.parent.name
        in ["native_buttons", "similar_targets", "visual_actions", "tune41", "tune42"]
    )
    for p in [*sources, lab / "live-policy38.md", lab / "commander40.md"]:
        header = None
        section = ""
        for i, line in enumerate(p.read_text().splitlines(), 1):
            if line.startswith("#"):
                section = line.lstrip("# ")
            if not line.startswith("|") or not line.endswith("|"):
                header = None
                continue
            fields = [s.strip() for s in line.strip("|").split("|")]
            if header is None:
                header = fields
                continue
            if all(not item.strip(": -") for item in fields):
                continue
            if len(fields) != len(header) or not any(c.isdigit() for c in line):
                continue
            yield dict(
                source=str(p.relative_to(lab)),
                line=i,
                section=section,
                entry=fields[0],
                metrics=" · ".join(f"{k}={v}" for k, v in zip(header[1:], fields[1:])),
            )


if __name__ == "__main__":
    for name, fn in [
        ("bench01", profile),
        ("pilot", candidates),
        ("auto", runs),
        ("replay", replay),
        ("scale28", earlier),
        ("sweep35", sweep),
        ("phases35", tables),
        ("prior_tables", records),
    ]:
        write(name + ".csv", fn())
