"""Export a coordinate-free ledger of forked command outcomes and measured rewards."""

from pathlib import Path
import collections, json, csv, sys
from train56 import read
from reward56 import score


def report(dst):
    dst = Path(dst)
    dst.mkdir(exist_ok=True, parents=True)
    rows = []
    stats = {}
    aliases = {}
    for stage, folder in enumerate(
        ["real", "second", "third", "fourth"]
        if "results4" in str(dst)
        else ["real", "second", "third"],
        1,
    ):
        for path in sorted(Path(folder).glob("*.npz")):
            e = read(path)
            meta = e["meta"]
            key = meta["key"]
            state = aliases.setdefault(meta["digest"], len(aliases) + 1)
            for arm, r in enumerate(meta["results"], 1):
                for step, part in enumerate(r.get("parts", [r]), 1):
                    if "kind" not in part:
                        raise ValueError("missing kind")
                    a, b = part["start"], part["end"]
                    rows.append(
                        dict(
                            round=stage,
                            split=e["split"],
                            state=state,
                            group=key,
                            arm=arm,
                            step=step,
                            distinct=meta["unique"],
                            tick=meta["tick"],
                            night=int(meta["night"]),
                            horizon=meta["horizon"],
                            ticks=part.get("span"),
                            seconds=b["t"],
                            command=r["label"].split(" → ")[step - 1]
                            if stage >= 2
                            else part["label"],
                            execution_label=part["label"],
                            kind=part["kind"],
                            ok=int(part["ok"]),
                            product_gain=part.get("product_gain"),
                            deaths=part["deaths"],
                            hp0=a["hp"],
                            hp1=b["hp"],
                            wood0=a["wood"],
                            wood1=b["wood"],
                            gain=part["gain"],
                            start_distance=part["dist"],
                            near=int(part["close"]),
                            clear=int(part["clear"]),
                            empty=int(part["stagnant"]),
                            far=int(part["far"]),
                            success=int(part["confirmed"]),
                            move=part["move"],
                            urgent=part["urgent"],
                            start_gear=len(a["gear"]),
                            end_gear=len(b["gear"]),
                            stock0=a["stock"],
                            stock1=b["stock"],
                            tools0=a["tier"],
                            tools1=b["tier"],
                            score=score(part),
                            return_arm=score(r),
                        )
                    )
        stats[str(stage)] = summary([r for r in rows if r["round"] == stage])
    if not rows:
        return
    stats["all"] = summary(rows)
    with (dst / "forks.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    (dst / "forks.json").write_text(json.dumps(stats, indent=2, sort_keys=True))
    print(stats["all"])


def summary(rows):
    groups = collections.defaultdict(list)
    for r in rows:
        groups[r["group"]].append(r)
    return dict(
        states=len(set(r["state"] for r in rows)),
        groups=len(groups),
        trajectories=sum(r["step"] == 1 for r in rows),
        steps=len(rows),
        varying=sum(
            len(set(r["return_arm"] for r in g)) > 1 and g[0]["distinct"] > 1
            for g in groups.values()
        ),
        multi=sum(g[0]["distinct"] > 1 for g in groups.values()),
        train=sum(
            g[0]["distinct"] > 1 and g[0]["split"] == "train" for g in groups.values()
        ),
        dev=sum(g[0]["split"] == "dev" for g in groups.values()),
        night_groups=sum(g[0]["night"] for g in groups.values()),
        deaths=sum(r["deaths"] for r in rows),
        far=sum(r["far"] for r in rows),
        success=sum(r["success"] for r in rows),
        close=sum(r["near"] for r in rows),
        clear=sum(r["clear"] for r in rows),
    )


if __name__ == "__main__":
    report(sys.argv[1] if len(sys.argv) > 1 else "results")
