"""Post-run observations only. The live planner and executor do not import this module."""

import score58 as s
import json, re, math
from pathlib import Path
from collections import Counter

IRON_GEAR = {f"iron_{k}" for k in ("boots", "leggings", "chestplate", "helmet")}
ORES = {"iron_ore", "deepslate_iron_ore", "raw_iron", "raw_iron_block", "iron_block"}


def recipe_costs(r):
    costs = Counter()
    for cost in r["recipe"]:
        n, num = cost.rsplit("×", 1)
        if not re.fullmatch("[a-z0-9_]+", n) or int(num) <= 0:
            raise ValueError("invalid recipe")
        costs[n] += int(num)
    return dict(costs)


def verified(r):
    if not s.made(r) or r["inputs"] <= 0 or not r["recipe"] or r["detail"] != "crafted":
        return False
    if not r["valid"] or not r["meta"]["think"]:
        return False
    if len({r[k]["life"] for k in ("before", "current", "after")}) != 1:
        return False
    costs = recipe_costs(r)
    if type(r["quantity"]) is not int or r["quantity"] < 1:
        return False
    for name in set(costs) | {r["name"]}:
        diff = r["after"]["stock"].get(name, 0) - r["current"]["stock"].get(name, 0)
        if diff != r["delta"].get(name, 0):
            return False
    return (
        all(r["delta"].get(n, 0) <= -qty for n, qty in costs.items())
        and r["delta"][r["name"]] >= r["quantity"]
    )


def craft_evidence(rows):
    out = []
    for r in rows:
        if r["kind"] != "craft":
            continue
        cost = recipe_costs(r)
        names = sorted(set(cost) | {r["name"]})

        def inv(phase):
            return {n: r[phase]["stock"].get(n, 0) for n in names}

        out.append(
            dict(
                step=r["i"],
                item=r["name"],
                quantity=r["quantity"],
                until=r["until"],
                cost=cost,
                before=inv("current"),
                after=inv("after"),
                exact_cost=all(r["delta"].get(n, 0) == -amt for n, amt in cost.items()),
                ack=r["detail"] == "crafted",
                same_life=not r["dead"]
                and len({r[k]["life"] for k in ("before", "current", "after")}) == 1,
                verified=verified(r),
            )
        )
    return out


def material_progress(r):
    # Do not interpret a changed terrain block or raw input as loot.
    return bool(
        s.ran(r)
        and r["kind"] == "gather"
        and not r["dead"]
        and r["ok"]
        and r["inputs"]
        and r["delta"].get("cobblestone", 0) > 0
    )


def dropped_tool_recovery(rows, deaths, limit):
    out = []
    for life, death in enumerate(deaths, 1):
        finish = deaths[life]["span"] if life < len(deaths) else limit
        same = [
            x
            for x in rows
            if x["before"]["life"] == life == x["after"]["life"]
            and death["span"] <= x["until"] <= finish
        ]

        def delay(f):
            return next(
                (round((x["until"] - death["span"]) / 20, 2) for x in same if f(x)),
                None,
            )

        out.append(
            dict(
                life=life,
                observed_s=round((finish - death["span"]) / 20, 2),
                wood_s=delay(s.received),
                crafted_pick_s=delay(
                    lambda x: verified(x) and x["name"].endswith("_pickaxe")
                ),
                held_pick_s=delay(
                    lambda x: str(x["after"]["held"]).endswith("_pickaxe")
                ),
            )
        )
    return out


def offered(r, kind, names):
    return any(a == kind and b in names for a, b in r["menu"])


def one(r):
    used = verified(r)
    return dict(
        workbench_after=int(r["after"]["station"] == "crafting_table"),
        table_place_ack=int(
            s.ran(r)
            and r["kind"] == "place"
            and r["name"] == "crafting_table"
            and r["inputs"] > 0
            and r["ok"]
            and not r["dead"]
            and r["after"]["station"] == r["name"]
        ),
        table_place_debit=int(s.placed(r) and r["name"] == "crafting_table"),
        cobble_added=r["delta"]["cobblestone"] if material_progress(r) else 0,
        wood_offered=int(any(s.wood(v["name"]) for v in r["gather"])),
        motion_m=r["move"],
        visual=int(s.ran(r) and r["kind"] in ("move", "play", "delegate")),
        gravel_or_dirt=int(
            s.ran(r)
            and r["name"] in ("dirt", "gravel")
            and r["kind"] in ("gather", "place")
        ),
        table_offer=int(offered(r, "craft", {"crafting_table"})),
        table_present=int(bool(r["current"]["station"])),
        tool_offer=int(offered(r, "craft", {"wooden_pickaxe"})),
        smelt_input_offer=int(offered(r, "smeltInput", ORES)),
        furnace_access=int(offered(r, "inspect", {"furnace", "blast_furnace"})),
        iron_stock=sum(r["after"]["stock"].get(i, 0) for i in IRON_GEAR),
        iron_resource=int(
            any(r["after"]["stock"].get(i, 0) > 0 for i in ORES | {"iron_ingot"})
        ),
        crafted=int(used),
        already=int(used and r["current"]["stock"].get(r["name"], 0) > 0),
        quantity=r["delta"].get(r["name"], 0) if used else 0,
        table=int(bool(r["requires_table"])),
        stone_pick_offer=int(offered(r, "craft", {"stone_pickaxe"})),
        stone_pick_held=int(r["after"]["held"] == "stone_pickaxe"),
        ore_offer=int(offered(r, "gather", ORES)),
        ore_needs_tool=int(any(z and z[0] in ORES for z in r["mining"])),
        raw_iron=max(0, r["delta"].get("raw_iron", 0)) if not r["dead"] else 0,
        ingots=max(0, r["delta"].get("iron_ingot", 0)) if not r["dead"] else 0,
        iron_gear_offer=int(offered(r, "craft", IRON_GEAR)),
        iron_worn=len(set(r["after"]["gear"].values()) & IRON_GEAR),
        service_ms=r["meta"].get("service_ms", r["meta"]["ms"]),
        queue_ms=r["meta"].get("queued_ms", 0),
    )


def stats(rows):
    events = [one(x) for x in rows]

    def count(k):
        return sum(x[k] for x in events)

    def first(f):
        x = next((x for x in rows if f(x)), None)
        return [x["i"], round(x["until"] / 20, 2)] if x else None

    crafts = [r for r in rows if verified(r)]
    return dict(
        table_place_attempts=sum(
            s.ran(x) and x["kind"] == "place" and x["name"] == "crafting_table"
            for x in rows
        ),
        table_place_ack=count("table_place_ack"),
        table_place_debit=count("table_place_debit"),
        first_wood_held=first(lambda x: x["after"]["held"] == "wooden_pickaxe"),
        first_cobble=first(material_progress),
        stone_gathers=sum(
            s.ran(x) and x["kind"] == "gather" and x["name"] == "stone" for x in rows
        ),
        cobble_receipts=sum(material_progress(x) for x in rows),
        cobble_gathered=count("cobble_added"),
        wood_available=count("wood_offered"),
        wood_selected=sum(s.harvest(x) for x in rows),
        visual=count("visual"),
        visual_no_input=sum(
            e["visual"] and not x["inputs"] for x, e in zip(rows, events)
        ),
        visual_move_1=sum(e["visual"] and (e["motion_m"] or 0) >= 1 for e in events),
        dirt_gravel=count("gravel_or_dirt"),
        table_offers=count("table_offer"),
        station_obs=count("table_present"),
        wood_pick_offers=count("tool_offer"),
        furnace_access=count("furnace_access"),
        iron_input_offers=count("smelt_input_offer"),
        iron_resource_obs=count("iron_resource"),
        iron_in_bag=max([e["iron_stock"] for e in events] or [0]),
        made=dict(Counter(x["name"] for x in crafts)),
        first_wood_pick=first(lambda x: verified(x) and x["name"] == "wooden_pickaxe"),
        first_stone_pick=first(lambda x: verified(x) and x["name"] == "stone_pickaxe"),
        first_stone_held=first(lambda x: x["after"]["held"] == "stone_pickaxe"),
        first_furnace=first(lambda x: verified(x) and x["name"] == "furnace"),
        first_use_stone=first(
            lambda x: (
                s.ran(x)
                and x["current"]["held"] == "stone_pickaxe"
                and x["kind"] == "gather"
                and s.gain(x)
            )
        ),
        stone_pick_offers=count("stone_pick_offer"),
        stone_held=count("stone_pick_held"),
        iron_mine_offers=count("ore_offer"),
        iron_tool_gaps=count("ore_needs_tool"),
        metal_offers=count("iron_gear_offer"),
        raw_gains=count("raw_iron"),
        ingot_gains=count("ingots"),
        iron_crafted=sorted({x["name"] for x in crafts if x["name"] in IRON_GEAR}),
        iron_worn=max([x["iron_worn"] for x in events] or [0]),
        furnace_placed=sum(
            s.placed(x) and x["name"] in ("furnace", "blast_furnace") for x in rows
        ),
        smelt_actions=sum(
            s.ran(x) and x["kind"] in ("smeltInput", "smeltFuel", "takeOutput")
            for x in rows
        ),
        recraft=count("already"),
        recraft_stick=sum(
            1
            for x in crafts
            if x["name"] == "stick" and x["current"]["stock"].get("stick", 0) > 0
        ),
        verified_craft=len(crafts),
        gross_verified=s.pct(x["meta"]["ms"] / 1000 for x in rows if x["valid"]),
        backend_verified=s.pct(
            x["meta"].get("service_ms", x["meta"]["ms"]) / 1000
            for x in rows
            if x["valid"]
        ),
        host_wait_s=round(count("queue_ms") / 1e3, 2),
        host_wait_turns=sum(x["queue_ms"] > 100 for x in events),
    )
