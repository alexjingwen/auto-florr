"""Read-only inventory replay. The mock transport records checks without sending to a game."""

import copy, json, sys, subprocess
from pathlib import Path
import team_mc as mc

root = Path(__file__).resolve().parent


def replay(mode):
    records = json.loads((root / "results/inventory-cases.json").read_text())
    recipes = json.loads(
        subprocess.check_output(
            ["node", root / "recipe58.cjs"], input=json.dumps(records).encode()
        )
    )
    out = []
    for c, opts in zip(records, recipes, strict=True):
        state = dict(
            gameMode="survival",
            health=20,
            life=1,
            workstation=c["station"],
            options=opts,
            inventory=list(c["stock"].items()),
        )
        raw = mc.interactions(state)
        menu = mc.planning_offers(state)
        names = sorted(v["name"] for v in menu.values())
        if mode == "base":
            assert names == c["menu"], (names, c["menu"])

        class Dry:
            fresh = state

            def _request(self, req, timeout):
                assert req == {"type": "state"}
                return dict(data=self.fresh)

            def perform(self, index):
                return {"would_submit": index}

        dry = Dry()
        checked = []
        for label, r in raw.items():
            role = dict(task="play", text=label, route=r)
            receipt = mc.verified_interaction(dry, state, role)
            if receipt:
                checked.append(r["name"])
            for change in (
                dict(life=2),
                dict(options=[]),
                dict(inventory=[]),
                dict(health=0),
            ):
                dry.fresh = dict(state, **change)
                assert not mc.verified_interaction(dry, state, role)
            dry.fresh = state
        assert sorted(checked) == names
        all_names = sorted(v["name"] for v in raw.values())
        if mode == "candidate":
            assert names == [k for k in all_names if k != state["workstation"]]
        out.append(
            dict(
                step=c["step"],
                available=all_names,
                offered=names,
                accepted_by_mock=sorted(checked),
            )
        )
    # Enumerate every offered craft in a recorded state, then ask Mineflayer
    # what would be available one recipe later. This does not execute a craft.
    starts = []
    links = []
    for c, opts, base in zip(records, recipes, out, strict=True):
        if c["step"] != 115:
            continue
        for o in opts:
            if o["name"] not in base["offered"]:
                continue
            stock = dict(c["stock"])
            for cost in o["cost"]:
                k, n = cost.rsplit("×", 1)
                stock[k] -= int(n)
                assert stock[k] >= 0
                if not stock[k]:
                    stock.pop(k)
            stock[o["name"]] = stock.get(o["name"], 0) + o["count"]
            links.append(o["name"])
            starts.append(dict(stock=stock, station=c["station"]))
    following = json.loads(
        subprocess.check_output(
            ["node", root / "recipe58.cjs"], input=json.dumps(starts).encode()
        )
    )
    next_tools = [
        name
        for name, opts in zip(links, following, strict=True)
        if any(o["name"] == "stone_pickaxe" for o in opts)
    ]
    assert next_tools == (["stick"] if mode == "candidate" else [])
    print("single craft paths to stone_pickaxe at #115", mode, next_tools)
    for row in out:
        if row["step"] == 115:
            row["one_step_to_stone_pickaxe"] = next_tools
    print(
        mode,
        [
            (
                x["step"],
                len(x["available"]),
                len(x["offered"]),
                "stick" in x["offered"],
                "stone_pickaxe" in x["offered"],
            )
            for x in out
        ],
    )
    (root / "results" / ("recipe-" + mode + ".json")).write_text(
        json.dumps(out, indent=2) + "\n"
    )


if __name__ == "__main__":
    assert sys.argv[1] in ("base", "candidate")
    replay(sys.argv[1])
