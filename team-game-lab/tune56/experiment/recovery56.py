"""Measure responses after an immobilized real-world state. No action targets or scripted inputs."""

import sys, importlib.util
from pathlib import Path

sys.path.insert(0, "recovery")
import policy56 as new_policy, team_mc as new_mc
from two56 import *


def local(file, alias):
    spec = importlib.util.spec_from_file_location(alias, file)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


original = local("secondrun/active/policy56.py", "control")
old_mc = local("src/team_mc.py", "base_mc")


def observe(w, variant):
    if variant:
        return w.view
    state = {k: v for k, v in w.start.items() if k != "tableProducts"}
    state["options"] = [r for r in state["options"] if r["kind"] != "clear"]
    return dict(w.view, state=state)


def query(w, variant, history):
    executor, policy = (new_mc, new_policy) if variant else (old_mc, original)
    frame = observe(w, variant)
    mission = executor.strategy55.objective()
    kb = retrieve56.library({"A": frame["state"]}, history, mission)
    previous = sys.modules.get("policy56")
    try:
        sys.modules["policy56"] = policy
        role = executor.plan({"A": frame}, previous=history, knowledge=kb)["A"]
    finally:
        sys.modules["policy56"] = previous
    expect = "recovery" if variant else "effects"
    if role.get("policyStats", {}).get("presentation") != expect:
        raise RuntimeError("invalid planner")
    return role


def dist(a, b):
    return round(math.dist([a[k] for k in "xyz"], [b[k] for k in "xyz"]), 3)


def attempt(idx, steps, n):
    dest = Path("recovery_data") / f"pair-{idx}-{steps}-{n}.json"
    dest.parent.mkdir(exist_ok=True)
    if dest.exists():
        return
    seed = sorted(x for x in Path("seeds").iterdir() if x.name.isdigit())[idx]
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=n) as pool:
        worlds = list(pool.map(lambda i: stack.enter_context(World(seed, i)), range(n)))
        first = worlds[0].start
        for w in worlds:
            compare(w, first)
        identity = hashlib.sha256(p.fmt(snap(first)).encode()).hexdigest()[:14]
        print(
            "start",
            idx,
            identity,
            first["safety"]["tick"],
            "clear",
            sum(o["kind"] == "clear" for o in first["options"]),
            "bench",
            len(first.get("tableProducts", [])),
            flush=True,
        )
        variants = (
            [False, True, True, False] if not idx % 2 else [True, False, False, True]
        )[:n]
        hist = [[] for w in worlds]
        arms = [[] for w in worlds]
        for step in range(steps):
            controls = {}
            commands = []
            for i, w in enumerate(worlds):
                tag = variants[i]
                if step == 0 and tag in controls:
                    role = copy.deepcopy(controls[tag])
                else:
                    role = query(w, tag, hist[i][-3:])
                controls[tag] = role
                commands.append(role)
            print("chosen", idx, step, [r["text"][:16] for r in commands], flush=True)
            jobs = [
                pool.submit(copy_context().run, run_one, w, r["text"], r, {}, 12)
                for w, r in zip(worlds, commands)
            ]
            results = [job.result() for job in jobs]
            for i, (r, w) in enumerate(zip(results, worlds)):
                old = w.start
                tick = w.query()
                w.view = w.bot.render_view(w.dir / "v.png")
                w.start = w.view["state"]
                w.start["safety"]["tick"] = tick
                new = w.start
                if new["life"] != r["end"]["life"]:
                    raise ValueError("unsampled change in life")
                a = {
                    k: r[k]
                    for k in (
                        "label",
                        "kind",
                        "ok",
                        "gain",
                        "deaths",
                        "confirmed",
                        "far",
                        "stagnant",
                        "move",
                    )
                }
                a.update(
                    free0=r["start"]["free"],
                    free1=r["end"]["free"],
                    product=r.get("product_gain"),
                    net=None
                    if new["life"] != first["life"]
                    else dist(first["pos"], new["pos"]),
                    height=None
                    if new["life"] != first["life"]
                    else round(new["pos"]["y"] - first["pos"]["y"], 3),
                )
                arms[i].append(a)
                status = (
                    "respawned"
                    if r["deaths"]
                    else dict(ok=r["ok"], kind=r["kind"], detail=r["detail"])
                )
                hist[i].append(
                    dict(
                        start={"A": old["pos"]},
                        end={"A": new["pos"]},
                        roles={"A": commands[i]},
                        inputs={"A": int(r["actions"] > 0)},
                        results={
                            "A": dict(
                                status=status,
                                delta=mc.inventory_delta(
                                    old["inventory"], new["inventory"]
                                ),
                            )
                        },
                        observedRisk={
                            "A": dict(health=old["health"], safety=old["safety"])
                        },
                        safety={"A": new["safety"]},
                        health={"A": new["health"]},
                        plannerSeconds=commands[i]["policyStats"]["seconds"],
                    )
                )
        result = dict(
            state=identity,
            tick=first["safety"]["tick"],
            arms=[
                dict(policy="recovery" if tag else "effects", steps=arm)
                for tag, arm in zip(variants, arms)
            ],
        )
        dest.write_text(json.dumps(result, ensure_ascii=False, indent=2))
        print("done", idx, [x[-1]["net"] for x in arms], flush=True)


if __name__ == "__main__":
    assert mc is new_mc
    mc.mc_controller.BRIDGE_JS = Path("recovery/mc_bridge.js").resolve()
    while resource_issue(loading=True):
        time.sleep(10)
    with mc.team_runtime.session(["A"], compact=True):
        for arg in sys.argv[1:]:
            while resource_issue():
                time.sleep(10)
            try:
                attempt(*map(int, arg.split(",")))
            except Exception:
                traceback.print_exc()
