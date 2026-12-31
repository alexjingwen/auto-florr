"""Public audit. Count distinct plans and separate repeated actions from differences in plans."""

import csv, json, statistics, sys
from pathlib import Path
from collections import defaultdict, Counter


def contrast(folder):
    groups = defaultdict(lambda: defaultdict(list))
    with (folder / "forks.csv").open() as f:
        for x in csv.DictReader(f):
            groups[x["group"]][int(x["arm"])].append(x)
    results = []
    for group, arms in groups.items():
        assert sorted(arms) == [1, 2, 3, 4]
        seq = defaultdict(list)
        for k, r in arms.items():
            commands = tuple(x["command"] for x in r)
            seq[commands].append(
                dict(
                    arm=k,
                    net=sum(int(x["gain"]) for x in r),
                    deaths=sum(int(x["deaths"]) for x in r),
                    return_arm=float(r[0]["return_arm"]),
                )
            )
        first = arms[1][0]
        assert int(first["distinct"]) == len(seq)
        assert (
            len(
                set(
                    (a[0]["state"], a[0]["tick"], a[0]["hp0"], a[0]["wood0"])
                    for a in arms.values()
                )
            )
            == 1
        )
        results.append(
            dict(
                group=group,
                split=first["split"],
                state=int(first["state"]),
                night=bool(int(first["night"])),
                plans=[
                    dict(
                        commands=labels,
                        outcomes=v,
                        mean=round(statistics.mean(r["return_arm"] for r in v), 6),
                    )
                    for labels, v in seq.items()
                ],
            )
        )
    return dict(
        groups=len(groups),
        different_first=sum(
            len({x["commands"][0] for x in g["plans"]}) > 1 for g in results
        ),
        different_full=sum(len(g["plans"]) > 1 for g in results),
        different_mean=sum(len({x["mean"] for x in g["plans"]}) > 1 for g in results),
        same_plan_different_rewards=sum(
            any(len({p["return_arm"] for p in x["outcomes"]}) > 1 for x in g["plans"])
            for g in results
        ),
        data=results,
    )


if __name__ == "__main__":
    report = contrast(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("results"))
    print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))
