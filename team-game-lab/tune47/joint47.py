"""Combine complete joint decisions. Offline labels never select actions in the live worker."""

import os, json
from pathlib import Path
from collections import Counter
from live47 import T, TAG, route38, digest
from dataset46 import cache, records
from plan46 import valid
from cache47 import rows

prev = Path(os.environ["PREV"])


def record(
    uid,
    game,
    frame,
    feature,
    r,
    kind,
    role="review",
    source="live",
    expected=None,
    annotation=None,
):
    a = r["action"]
    target = annotation or a
    return dict(
        id=uid,
        game=game,
        source=source,
        frame=str(frame),
        sha=digest(frame),
        features=str(feature),
        planner=r.get("planner", route38.MODEL),
        goal=r["goal"],
        model=r.get("diagnostics", {}).get("reader", r.get("model", TAG)),
        start=r.get("start", r.get("cursor")),
        action=a,
        evidence=kind,
        split=role,
        expected=expected,
        supervision="corrected"
        if annotation
        else "observed"
        if role == "fit"
        else None,
        target=target if role == "fit" else None,
    )


def allpairs():
    for r in rows("florr"):
        f = T / "florr" / r["file"]
        ok = r.get("sent") and r.get("after") == "playing"
        yield record(
            "florr/" + f.stem,
            "florr",
            f,
            f.with_suffix(".npz"),
            r,
            "entered" if ok else "guest_entry" if r.get("sent") else "idle",
            "fit" if ok else "review",
        )
    for r in rows("history"):
        i = r["i"]
        ok = r["command_match"] and r["hit"]
        role = "eval" if i % 5 == 4 else "fit" if ok else "review"
        yield record(
            "history/" + str(i),
            "florr",
            Path(r["frame"]),
            T / "history" / f"{i}.npz",
            r,
            "matched"
            if ok
            else "planner_miss"
            if not r["command_match"]
            else "actor_miss",
            role,
            "replay",
            r["expected"],
        )
    for r in rows("connection"):
        i = r["i"]
        yield record(
            f"connection/{i}",
            "florr",
            T / "connection" / f"{i}.png",
            T / "connection" / f"{i}.npz",
            r,
            "observe",
            "fit" if r["idle"] and "等待" in r["goal"] else "review",
            "replay",
        )
    for n in range(1, 7):
        folder = f"mc{n}"
        for r in rows(folder):
            i = r["i"]
            ap = r["receipt"]["applied"]
            release = r["idle"] and r["receipt"]["released"]
            kind = (
                "release"
                if release
                else "empty"
                if r["idle"]
                else "inventory"
                if r["after"]["inventory"] != r["before"]["inventory"]
                else "press"
                if any(x.get("lb") == "press" for x in ap)
                else "motion"
            )
            role = (
                "eval"
                if n in [2, 6]
                else "fit"
                if release or (n == 3 and i in (0, 5, 9)) or n == 5
                else "review"
            )
            annotation = None
            if n == 1 and i in [6, 7, 9, 10, 12, 14, 16]:
                # The logged outcome was a look, but this request unambiguously asked to dig.
                annotation = rows("mc3")[0]["action"]
                kind = "wrong_gesture"
                role = "fit"
            yield record(
                f"{folder}/{i}",
                "mc",
                T / folder / f"{i}.png",
                T / folder / f"{i}.npz",
                r,
                kind,
                role,
                annotation=annotation,
            )
    for run in ["run1", "run2", "run3"]:
        data = list(records(run))
        for j, r in enumerate(data):
            g = r["game"]
            idx = r["step"]
            x = r.get("state0", {})
            y = r.get("state1", {})
            changed = x.get("cell") != y.get("cell")
            setup = (
                g == "dock"
                and not any(r["action"]["keys_33ms"])
                and j + 1 < len(data)
                and data[j + 1]["episode"] == r["episode"]
                and data[j + 1]["score_delta"] > 0
            )
            kind = (
                "invalid_goal"
                if not valid(r["goal"])
                else "idle"
                if r["empty"]
                else "unsent"
                if not r["sent"]
                else "passive"
                if g == "runner"
                else "gain"
                if r["score_delta"] > 0
                else "approach"
                if setup
                else "cell"
                if changed
                else "unresolved"
            )
            if run == "run3" and g == "runner" and idx == 0:
                assert x["lane"] == 2 and y["lane"] == 3
                kind = "lane"
            if run == "run3" and g == "lights" and idx == 1:
                kind = "wrong_key"
            role = (
                "eval"
                if run == "run2" or (run == "run1" and r["episode"][:2] == "02")
                else "fit"
                if kind in ("gain", "approach", "cell", "lane")
                else "review"
            )
            if not valid(r["goal"]):
                role = "review"
            yield record(
                r["id"],
                g,
                prev / run / "frames" / r["before"],
                cache(r),
                r,
                kind,
                role,
                "prior_live",
            )
    labels = {
        r["i"]: r
        for r in map(json.loads, (T / "team/plans.jsonl").read_text().splitlines())
    }
    for e in rows("team"):
        i = e["i"]
        r = labels[i]
        assert r["sha"] == e["digest"]
        ok = (e["result"] == "score" and r["expected"] in r["goal"]) or (
            e["result"] == "wait" and "等待" in r["goal"]
        )
        role = "eval" if e["game"] == "cabinet" else "fit" if ok else "review"
        yield record(
            "team/" + str(i),
            e["game"],
            T / "team" / r["frame"],
            T / "team" / f"{i}.npz",
            r,
            e["result"],
            role,
            "live",
            r["expected"],
        )


def export():
    seen = set()
    data = list(allpairs())
    for r in data:
        if r["split"] != "fit":
            continue
        k = (r["sha"], r["goal"], str(r["start"]))
        if k in seen:
            r.update(split="duplicate", target=None, supervision=None)
        seen.add(k)
        assert Path(r["features"]).is_file()
    fit = {r["sha"] for r in data if r["split"] == "fit"}
    for r in data:
        if r["split"] == "eval" and r["sha"] in fit:
            r["split"] = "overlap"
    for name, group in [
        ("joint", data),
        ("fit", [r for r in data if r["split"] == "fit"]),
        ("review", [r for r in data if r["split"] == "review"]),
    ]:
        with (T / f"{name}.jsonl").open("w") as f:
            for r in group:
                print(json.dumps(r, ensure_ascii=False), file=f)
        print(name, len(group), Counter(r["game"] for r in group))


if __name__ == "__main__":
    export()
