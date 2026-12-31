"""One GRPO command per trajectory, then observe actual outcomes in replicas.
Every fresh threat retains the production emergency actor. No oracle controls.
"""

from pathlib import Path
import math, sys, os, json, time, traceback, hashlib, copy, random
import numpy as np
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from world56 import World
from records56 import store

sys.path.insert(0, "src")
from check import data
import policy56 as p, team_mc as mc
from compact_act_server import resource_issue


def snap(s):
    r = s["safety"]
    return dict(
        hp=s["health"],
        food=s["food"],
        position=s["pos"],
        inventory=s["inventory"],
        enemy=r["enemy"],
        distance=r["enemyDistance"],
        gear=p.equipment(s),
        selected=s.get("selected"),
        night=r["night"],
        angle=[s.get("yaw"), s.get("pitch")],
    )


def measure(s):
    return dict(
        hp=round(s["health"], 3),
        food=s["food"],
        enemy=s["safety"]["enemy"],
        distance=s["safety"]["enemyDistance"],
        life=s["life"],
        free=s.get("capacity", {}).get("free"),
        wood=sum(n for k, n in s["inventory"] if k.endswith(("_log", "_stem"))),
        gear=p.equipment(s),
        tier=sum(
            1
            for k, n in s["inventory"]
            if k.endswith(
                ("_pickaxe", "_axe", "_boots", "_helmet", "_chestplate", "_leggings")
            )
            or k == "shield"
        ),
        stock=sum(
            1
            for k, n in s["inventory"]
            if k.startswith(("raw_", "iron_ingot", "diamond"))
        ),
    )


def compare(w, first):
    s = w.start
    if snap(s) != snap(first):
        raise ValueError("initial state diverged")
    if s["safety"]["tick"] != first["safety"]["tick"]:
        raise ValueError("clock mismatch")
    return True


def run_one(w, label, original, obs, horizon=18):
    s = w.start
    bot = w.bot
    view = w.view
    r = copy.deepcopy(original)
    if r.get("route"):
        if label not in data(s)[1]:
            raise ValueError("choice absent on a clone")
        r["route"] = data(s)[1][label]
    request = mc.strategy55.delegation(r)
    start = measure(s)
    target = {}
    if "index" in r.get("route", {}):
        target = s["options"][r["route"]["index"]]
    prior = dict(health={"A": s["health"]}, safety={"A": s["safety"]})
    trace = []
    actions = 0
    ok = False
    details = ""
    n = 0
    urgent = 0
    w.send("tick unfreeze")
    t = time.monotonic()
    while True:
        if n == 0:
            active = r
        else:
            local = mc.new_emergency({"A": s}, prior)
            if local:
                active = local["A"]
                urgent += 1
            elif request and n < request[0] and s["life"] == w.start["life"]:
                active = r
            else:
                active = None
        prior = dict(health={"A": s["health"]}, safety={"A": s["safety"]})
        sent = 0
        if active and active["task"] != "wait":
            if mc.native_option(active):
                if active["route"]["kind"] == "secure":
                    result = bot._request({"type": "secure"}, timeout=25)
                else:
                    result = mc.verified_interaction(bot, s, active)
                ok = bool(result and result.get("ok"))
                details = str((result or {}).get("detail") or "")[:150]
                sent = int(ok)
            else:
                view = bot.render_view(w.dir / "v.png")
                if view["state"]["life"] == s["life"]:
                    pred = mc.visual_walk(view, active) or mc.predict_step(
                        "A", view, active, []
                    )
                    action = pred.get("action")
                    if action and w.state()["life"] == s["life"]:
                        if active.get("urgent") or active.get("delegated"):
                            action = dict(action, urgent=True)
                        try:
                            bot.continuous = bool(
                                active.get("urgent") or active.get("delegated")
                            )
                            sent = len(bot.apply(action))
                        except RuntimeError as err:
                            if "input cancelled" not in str(err):
                                raise
                            details = "input cancelled"
                        finally:
                            bot.continuous = False
                if n == 0:
                    ok = bool(sent)
            actions += sent
        time.sleep(0.35 if active else 0.65)
        s = w.state()
        elapsed = time.monotonic() - t
        trace.append(dict(t=round(elapsed, 2), **measure(s)))
        n += 1
        if elapsed >= horizon:
            break
    w.send("tick freeze")
    # A death packet can arrive between the last poll and the simulation barrier.
    # Wait for the replica's acknowledgement and observe it before computing reward.
    w.query()
    s = w.state()
    trace.append(dict(t=round(time.monotonic() - t, 2), **measure(s)))
    # A change in the bridge life counter is an in-world death, independent of input.
    end = trace[-1]
    deaths = max(0, end["life"] - start["life"])
    wood = end["wood"] - start["wood"]
    same = mc.stock_counts(s).get(target.get("name"), 0) - mc.stock_counts(w.start).get(
        target.get("name"), 0
    )
    far = (
        target.get("kind") == "gather"
        and target["name"].endswith(("_log", "_stem"))
        and target["distance"] >= 10
    )
    armor = len(end["gear"]) - len(start["gear"])
    # Distances, execution receipts and raw action counts do not count as success.
    close = [
        i
        for i, f in enumerate([start] + trace)
        if (f["distance"] if f["distance"] is not None else 100) <= 3
    ]
    clear = bool(
        close
        and not deaths
        and close[-1] < len(trace) - 2
        and len(trace) >= 2
        and all(f["distance"] is None or f["distance"] >= 6 for f in trace[-2:])
    )
    delta = mc.displacement(w.start["pos"], s["pos"])
    stagnant = (
        not ok
        and not actions
        and delta < 0.1
        and start["wood"] == end["wood"]
        and r["task"] != "wait"
    )
    hp = 0 if deaths else (end["hp"] - start["hp"]) / 20
    equip = max(
        -1,
        min(
            1,
            armor
            + 0.4 * (end["stock"] - start["stock"])
            + 0.25 * (end["tier"] - start["tier"]),
        ),
    )
    from reward56 import score

    kind = (r.get("route") or {}).get("kind") or r["task"]
    row = dict(
        label=label,
        kind=kind,
        start=start,
        end=end,
        deaths=deaths,
        far=far,
        dist=target.get("distance"),
        gain=wood,
        confirmed=bool(far and same > 0 and wood > 0),
        close=bool(close),
        clear=clear,
        stagnant=stagnant,
        ok=ok,
        actions=actions,
        urgent=urgent,
        move=round(delta, 2),
        detail=details,
        trace=trace,
    )
    if kind == "craft":
        row["product_gain"] = int(same)
        row["ok"] = bool(ok and same > 0)
    row["score"] = score(row)
    return row


def group(idx, seq, base, tag, split="train", horizon=18, n=4):
    key = f"{tag}{idx:02d}-{seq:02d}"
    dest = Path("real") / (key + ".npz")
    if dest.exists():
        return
    start = time.monotonic()
    seed = (
        sorted(x for x in Path("seeds").iterdir() if x.name.isdigit())[idx]
        if idx < 10
        else Path("seeds") / json.loads(Path("family.json").read_text())[str(idx)]
    )
    print("begin", key, time.strftime("%T"), flush=True)
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=n) as pool:

        def openworld(i):
            return stack.enter_context(World(seed, i))

        worlds = list(pool.map(openworld, range(n)))
        first = worlds[0].start
        for w in worlds:
            compare(w, first)
        if first["safety"]["night"]:
            horizon = 28
        obs, routes = data(first)
        # Alternate user-level training objectives. No action targets or preferred route.
        if seq % 3 == 1:
            obs["任务"] = (
                "尽量活到次日，避免重生后反复受袭。评估安全地形、遮挡、补给和装备的实际效果。"
            )
        if seq % 3 == 2:
            obs["任务"] = (
                "生存优先。寻找并带回起距至少10格的原木，以背包实际增加验收，兼顾防护和工具。"
            )
        labels = p.display(routes, mc.strategy54.MANEUVER)
        d = p.Decision(
            "minecraft", obs, list(labels), base, temp=2.15 if seq % 2 == 0 else 2.85
        )
        rng = np.random.default_rng(55008 + idx * 709 + seq)
        draws = [d.draw(rng) for _ in worlds]
        unique = list(dict.fromkeys(x[0] for x in draws))
        role = {
            name: p.role(labels[name], routes, obs, mc.strategy54.MANEUVER, "base56")
            for name in unique
        }
        digest = hashlib.sha256(p.fmt(snap(first)).encode()).hexdigest()[:14]
        print(
            "ready",
            key,
            first["safety"]["tick"],
            digest,
            [s[:31] for s, _ in draws],
            flush=True,
        )

        def one(w, s):
            return run_one(w, labels[s], role[s], obs, horizon)

        futures = [
            pool.submit(copy_context().run, one, w, s)
            for w, (s, _) in zip(worlds, draws)
        ]
        results = [f.result() for f in futures]
        for j, (w, row) in enumerate(zip(worlds, results)):
            # Preserve naturally occurring live follow-up states with provenance.
            t1 = w.query()
            row["span"] = (t1 - first["safety"]["tick"]) % 24000
            if (
                idx < 10
                and row["end"]["hp"] > 0
                and (row["end"]["enemy"] or row["gain"] or j == 0)
            ):
                import subprocess

                child = Path("seeds") / f"next-{key}-{j}"
                w.save()
                if not child.exists():
                    subprocess.run(["cp", "-cR", w.dir / "world", child], check=True)
        rewards = [a["score"] for a in results]
        print(
            "end",
            key,
            "scores",
            rewards,
            "deaths",
            [a["deaths"] for a in results],
            "gain",
            [a["gain"] for a in results],
            int(time.monotonic() - start),
            flush=True,
        )
        meta = dict(
            key=key,
            digest=digest,
            tick=first["safety"]["tick"],
            night=first["safety"]["night"],
            horizon=horizon,
            unique=len(unique),
            results=results,
        )
        store(dest, d, draws, rewards, "minecraft", split, meta)


def main():
    base, _ = p.load(".", None)
    mc.mc_controller.BRIDGE_JS = Path("src/mc_bridge.js").resolve()
    tasks = [tuple(map(int, x.split(","))) for x in sys.argv[1:]]
    while resource_issue(loading=True):
        time.sleep(10)
    with mc.team_runtime.session(["A"], compact=True):
        for idx, seq in tasks:
            if Path("stop_trials").exists():
                break
            while resource_issue():
                time.sleep(10)
            try:
                group(idx, seq, base, "q", split="dev" if idx in (4, 5, 7) else "train")
            except Exception as e:
                traceback.print_exc()


if __name__ == "__main__":
    main()
