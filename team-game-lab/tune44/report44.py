"""Audit local evidence and export only counts, never images or prompts."""

import csv, json, ast, statistics, os
from collections import Counter, defaultdict
from pathlib import Path

D = Path(os.environ["D"])
OUT = Path(__file__).resolve().parent / "results"


def rows(file):
    return list(map(json.loads, file.read_text().splitlines()))


def emit(file, records):
    OUT.mkdir(exist_ok=True)
    with open(OUT / (file + ".csv"), "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(records[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


def classify(row):
    seq = row["steps"]
    if row["wait"]:
        return (
            "wait"
            if seq == ["wait"]
            else "invalid_wait"
            if "invalid" in seq
            else "misfire"
        )
    if "score" in seq:
        return "score"
    if set(seq) == {"idle"}:
        return "empty"
    if "invalid" in seq:
        return "invalid"
    return "other"


def games():
    output = []
    for group in ("pair", "second", "third", "confirm"):
        byid = defaultdict(list)
        counts = defaultdict(Counter)
        for r in rows(D / group / "events.jsonl"):
            byid[r["i"]].append(r)
            counts[(r["model"], r["game"])][classify(r)] += 1
        assert set(byid) == set(range(48))
        models = {r["model"] for r in byid[0]}
        assert len(models) == 3
        for batch in byid.values():
            assert len(batch) == 3 and {r["model"] for r in batch} == models
            assert len({r["digest"] for r in batch}) == 1 and all(
                r["before"] == batch[0]["before"] for r in batch
            )
        for (model, game), c in sorted(counts.items()):
            if model == "precision44":
                model = "balance44+local" if group == "third" else "replay44+local"
            output.append(
                dict(
                    group=group,
                    model=model,
                    game=game,
                    **{
                        k: c[k]
                        for k in (
                            "score",
                            "empty",
                            "other",
                            "invalid",
                            "wait",
                            "misfire",
                            "invalid_wait",
                        )
                    },
                )
            )
    emit("games", output)


def mc():
    models = (
        ["transfer43"] * 2
        + ["robust44"] * 2
        + ["joint44", "wide44"]
        + ["balance44"] * 5
        + ["replay44"] * 3
    )
    output = []
    for n, m in enumerate(models, 1):
        a = rows(D / f"mc{n}" / "events.jsonl")
        assert [r["i"] for r in a] == list(range(len(a)))
        states = [r[k] for r in a for k in ("before", "after")]
        assert all(s["gameMode"] == "survival" for s in states)
        terminal = [
            ast.literal_eval(line[5:])
            for line in (D / f"mc{n}.log").read_text().splitlines()
            if line.startswith("stop {")
        ]
        states += terminal
        assert all(r["receipt"]["type"] == "inputResult" for r in a)
        items = lambda s: sum(c for k, c in s["inventory"] if k == "dirt")
        lb = Counter(b["lb"] for r in a for b in r["receipt"]["applied"] if "lb" in b)
        output.append(
            dict(
                trial=n,
                model=m,
                packets=len(a),
                empty=sum(r["idle"] for r in a),
                swing=lb["swing"],
                dig_started=lb["press"],
                held_without_target=sum(
                    "lb" in r["receipt"]["held"] and r["before"]["cursor"] is None
                    for r in a
                ),
                min_health=round(min(s["health"] for s in states), 2),
                deaths=max(s["life"] for s in states),
                before=items(states[0]),
                after=items(states[-1]),
                median_agent_ms=round(
                    1000 * statistics.median(r["elapsed"] for r in a)
                ),
                median_planner_ms=round(
                    1000 * statistics.median(r["q"]["seconds"] for r in a)
                ),
                mlx_peak_gib=max(r["peak"] for r in a),
            )
        )
    emit("mc", output)


def replay():
    output = []
    for f in ("shifts", "check", "anchorcheck"):
        for line in (D / (f + ".log")).read_text().splitlines():
            left, rest = line.split(") ", 1)
            scale, tag = ast.literal_eval(left + ")")
            c = Counter(ast.literal_eval(rest))
            if tag == "precision44":
                tag = {
                    "shifts": "balance44+local",
                    "check": "replay44+local",
                    "anchorcheck": "anchor16+local",
                }[f]
            output.append(
                dict(
                    batch=f,
                    scale=scale,
                    model=tag,
                    **{k: c[k] for k in ("hit", "empty", "other", "wait", "misfire")},
                )
            )
    emit("florr_replay", output)


def training():
    output = []
    for f in ("train", "refine", "balance", "final"):
        lines = (D / (f + ".log")).read_text().splitlines()
        total = sum(ast.literal_eval(lines[0][8:-1]).values())
        for l in lines[1:]:
            name, epoch, last, peak = l.split()
            output.append(
                dict(
                    model=name,
                    training_pairs=total,
                    epoch=epoch,
                    last_batch_loss=last,
                    mlx_peak_gib=round(float(peak), 4),
                )
            )
    emit("training", output)
    more = []
    for tag in ("pref", "anchor"):
        lines = (D / (tag + ".log")).read_text().splitlines()
        _, negative, positive, references = lines[0].split()
        for line in lines[1:]:
            step, objective, peak = line.split()
            more.append(
                dict(
                    method=tag,
                    step=step,
                    negative_pairs=negative,
                    positive_pairs=positive,
                    reference_count=references,
                    objective=objective,
                    mlx_peak_gib=peak,
                )
            )
    emit("preference", more)


if __name__ == "__main__":
    games()
    mc()
    replay()
    training()
