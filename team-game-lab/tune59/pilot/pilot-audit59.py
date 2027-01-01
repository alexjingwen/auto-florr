"""Half-cycle placement probes. Keep all steps and results separate from the natural three-day baseline."""

from pathlib import Path
import json
import stages59 as a
import score58 as s


def measure(name):
    d = Path("runs") / name
    m = s.read(d, "start")
    orig = s.read(Path("../runs") / name, "start")
    assert all(
        m[key] == orig[key]
        for key in (
            "model",
            "budget",
            "effort",
            "seed",
            "mission",
            "start",
            "knowledge",
            "tick",
            "scenario",
            "keep",
            "kb",
            "code",
        )
    )
    assert m["app"] != orig["app"]
    final = s.read(d, "done")
    clock = s.load(d, "clock")
    assert (
        final["app"] == m["app"]
        and m["goal"] == 12000
        and final["span"] == clock[-1]["span"] >= m["goal"]
    )
    assert all((m["tick"] + x["span"]) % 24000 == x["tick"] for x in clock)
    assert all(0 <= b["span"] - x["span"] <= 3200 for x, b in zip(clock, clock[1:]))
    rows = [x for x in s.load(d, "turn") if x["until"] <= 12000]
    info = s.summary(d)
    assert not any(
        s.ran(x)
        and not (x["valid"] and x["meta"]["think"] and x["meta"]["finish"] == "stop")
        for x in rows
    )

    def placements(arm):
        return [
            r
            for r in s.load(Path("../runs") / arm, "turn")
            if r["until"] <= 72000
            and s.ran(r)
            and r["kind"] == "place"
            and r["name"] == "crafting_table"
        ]

    first = placements("c35")[0]["uid"]
    assert first and first == placements("cflash")[0]["uid"]
    baseline = [
        dict(
            i=r["i"],
            same_support=first == r["uid"],
            ok=r["ok"],
            deployed=a.one(r)["table_place_ack"],
        )
        for r in placements(name)
    ]

    # "cmd" is a private menu label, copied to no published results.
    def detail(x):
        return dict(
            i=x["i"],
            until=x["until"],
            kind=x["kind"],
            item=x["name"],
            attempt=x["status"],
            ok=x["ok"],
            thinking=x["meta"]["think"],
            error=x["meta"].get("error"),
            ms=x["meta"]["ms"],
            same_support=first == x["uid"]
            if x["kind"] == "place" and x["name"] == "crafting_table"
            else None,
            sneak=x["cmd"].startswith("潜行放置 "),
            deployed=a.one(x)["table_place_ack"],
            table=x["after"]["station"] == "crafting_table",
            held=x["after"]["held"] if s.equipment(x["after"]["held"]) else "",
            displacement=x["move"],
            life=x["after"]["life"],
        )

    return dict(
        baseline_table_placements=baseline,
        identity=m,
        span=final["span"],
        seconds=clock[-1]["t"],
        stages=a.stats(rows),
        steps=[detail(x) for x in rows],
        craft_evidence=a.craft_evidence(rows),
        **{
            k: info[k]
            for k in (
                "thinking",
                "valid",
                "requests",
                "executed",
                "deaths",
                "memory",
                "censored",
            )
        },
    )


if __name__ == "__main__":
    data = [measure(k) for k in ("c35", "cflash")]
    a1, a2 = [x["identity"] for x in data]
    assert {k for k in a1 if a1[k] != a2[k]} == {"model", "arm"}
    Path("pilot.json").write_text(
        json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    )
    for x in data:
        print(
            x["identity"]["arm"],
            x["span"],
            x["requests"],
            x["thinking"],
            x["stages"]["first_stone_pick"],
            [
                (z["i"], z["item"], z["sneak"], z["ok"], z["deployed"])
                for z in x["steps"]
                if z["kind"] == "place"
            ],
        )
