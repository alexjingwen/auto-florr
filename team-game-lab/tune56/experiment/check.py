import os, sys, json, time, random

sys.path.insert(0, "src")
import policy56 as p, team_mc as mc
from pathlib import Path
import numpy as np


def data(s):
    routes = mc.planning_offers(s)
    lines = mc.passages(s)
    routes.update(mc.routes_for(s))
    routes.update(mc.strategy54.walking_choices(lines))
    mission = Path("mission.txt").read_text().strip()
    kb = mc.game_knowledge.context(
        "minecraft", query=mc.strategy53.describe(s, [], "A") + "\n" + mission
    )
    obs = p.describe(
        s, mission, lines, mc.stock_counts(s), mc.strategy55.offer_table(s), kb, []
    )
    return obs, routes


if __name__ == "__main__":
    s = json.load(open("case.json"))
    o, r = data(s)
    b, _ = p.load(".", None)
    st = time.time()
    d = p.Decision("minecraft", o, p.menu(r, mc.strategy54.MANEUVER), b, temp=2.4)
    print("init", len(d.prompt), len(r), time.time() - st, flush=True)
    g = np.random.default_rng(59)
    for i in range(6):
        name, steps = d.draw(g if i else None)
        print(name[:45], len(steps), time.time() - st, len(d.cache), flush=True)
