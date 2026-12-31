"""Recompute both forked-episode reward ledgers, terminal contrasts and split counts."""

from pathlib import Path
import math, csv, json, sys
from collections import defaultdict
from reward56 import score


def numeric(text):
    if text == "":
        return None
    try:
        return int(text)
    except ValueError:
        try:
            return float(text)
        except ValueError:
            return text


def check(path):
    with (path / "forks.csv").open() as f:
        rows = [{k: numeric(v) for k, v in x.items()} for x in csv.DictReader(f)]
    arms = defaultdict(list)
    groups = defaultdict(list)
    states = defaultdict(set)
    dists = []
    swaps = []
    for r in rows:
        assert r["gain"] == r["wood1"] - r["wood0"]
        if r["round"] >= 3 and r["kind"] == "craft":
            assert r["product_gain"] is not None
            assert not r["ok"] or r["product_gain"] > 0
        assert not r["success"] or (
            r["gain"] > 0 and r["far"] and r["start_distance"] >= 10
        )
        groups[r["group"]].append(r)
        states[r["state"]].add(r["split"])

        def replay(j):
            return dict(
                hp=r["hp" + j],
                stock=r["stock" + j],
                tier=r["tools" + j],
                gear=[1] * r[("start" if j == "0" else "end") + "_gear"],
            )

        part = dict(
            start=replay("0"),
            end=replay("1"),
            deaths=r["deaths"],
            gain=r["gain"],
            kind=r["kind"],
            ok=r["ok"],
            clear=r["clear"],
            confirmed=r["success"],
            stagnant=r["empty"],
        )
        assert math.isclose(score(part), r["score"], abs_tol=1e-6), (
            r["group"],
            r["arm"],
            r["step"],
        )
        arms[(r["group"], r["arm"])].append((r, part))
        if r["success"]:
            dists.append(r["start_distance"])
    for g in groups.values():
        assert (
            len(
                {
                    (
                        r["state"],
                        r["tick"],
                        r["hp0"],
                        r["wood0"],
                        r["start_gear"],
                        r["stock0"],
                    )
                    for r in g
                    if r["step"] == 1
                }
            )
            == 1
        )
        assert len({r["arm"] for r in g}) == 4
    for k, parts in arms.items():
        expected = parts[0][0]["return_arm"]
        assert len(parts) == min(2, parts[0][0]["round"])
        deaths = sum(v["deaths"] for r, v in parts)
        assert deaths == 0 or expected < 0
        assert math.isclose(
            expected,
            score(dict(parts=[p for r, p in parts], deaths=deaths)),
            abs_tol=1e-6,
        )
        if (
            len(parts) == 2
            and parts[0][0]["far"]
            and parts[0][0]["gain"] == 0
            and parts[1][0]["gain"] > 0
        ):
            swaps.append(k)
    assert all(len(s) == 1 for s in states.values())
    info = json.loads((path / "forks.json").read_text())["all"]
    assert (
        info["groups"] == len(groups)
        and info["trajectories"] == len(arms)
        and info["steps"] == len(rows)
    )
    assert info["success"] == len(dists) and info["deaths"] == sum(
        r["deaths"] for r in rows
    )
    print(
        "OK",
        len(arms),
        "rollouts;",
        len(dists),
        "direct distant gains;",
        len(swaps),
        "later gains",
    )


if __name__ == "__main__":
    check(Path(sys.argv[1] if len(sys.argv) > 1 else "results"))
