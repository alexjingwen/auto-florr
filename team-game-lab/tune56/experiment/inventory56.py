"""Test two prompt representations with a common policy and no operator decisions."""

from two56 import *

sys.path.insert(0, "inventory")
variant = os.getenv("PRESENTATION", "variant")
if variant == "effects":
    import policy_effects as alt
else:
    import policy_variant as alt
prefix = "vs" if variant == "variant" else variant


def decide(frame, policy, mission, base, model, prior):
    state = dict(frame, pressure56=mc.strategy55.pressure(frame, [], "A"))
    obs, routes = observation(state, mission, prior)
    labels = policy.display(routes, mc.strategy54.MANEUVER)
    assert set(labels.values()) == set(p.menu(routes, mc.strategy54.MANEUVER))
    d = policy.Decision("minecraft", obs, list(labels), base, model, 1.0)
    chosen, _ = d.draw()
    command = labels[chosen]
    return (
        command,
        policy.role(command, routes, obs, mc.strategy54.MANEUVER, "qwen56"),
        obs,
    )


def check(idx, base, m):
    dest = Path("inventory") / f"{prefix}-{idx}.json"
    if dest.exists():
        return
    seeds = sorted(x for x in Path("seeds").iterdir() if x.name.isdigit())
    seed = seeds[idx]
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=4) as pool:
        worlds = list(pool.map(lambda i: stack.enter_context(World(seed, i)), range(4)))
        first = worlds[0].start
        for w in worlds:
            compare(w, first)
        mission = Path("mission.txt").read_text().strip()
        identity = hashlib.sha256(p.fmt(snap(first)).encode()).hexdigest()[:14]
        print(
            idx,
            identity,
            first["safety"]["tick"],
            "free",
            first["capacity"]["free"],
            flush=True,
        )
        plans = ["original", "variant", "variant", "original"]
        if idx % 2:
            plans = plans[1:] + plans[:1]
        history = [[] for w in worlds]
        arms = [[] for w in worlds]
        for step in (0, 1):
            tasks = []
            cache = {}
            for j, w in enumerate(worlds):
                tag = plans[j]
                if step == 0 and tag in cache:
                    task = cache[tag]
                else:
                    task = decide(
                        w.start,
                        p if tag == "original" else alt,
                        mission,
                        base,
                        m,
                        history[j],
                    )
                    cache[tag] = task
                tasks.append(task)
            print("chosen", idx, step, [t[0][:22] for t in tasks], flush=True)
            jobs = [
                pool.submit(copy_context().run, run_one, w, *task, 14)
                for w, task in zip(worlds, tasks)
            ]
            results = [job.result() for job in jobs]
            for j, (r, w) in enumerate(zip(results, worlds)):
                a = {
                    k: r[k]
                    for k in (
                        "label",
                        "kind",
                        "ok",
                        "gain",
                        "deaths",
                        "score",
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
                )
                arms[j].append(a)
                if step == 0:
                    tick = w.query()
                    w.view = w.bot.render_view(w.dir / "v.png")
                    w.start = w.view["state"]
                    w.start["safety"]["tick"] = tick
                    if w.start["life"] != r["end"]["life"]:
                        raise ValueError("unsampled change in life")
                    history[j].append(
                        [
                            r["label"][:46],
                            r["ok"],
                            r["detail"][:60],
                            r["gain"],
                            r["move"],
                        ]
                    )
        result = dict(
            state=identity,
            tick=first["safety"]["tick"],
            arms=[dict(policy=k, steps=arm) for k, arm in zip(plans, arms)],
        )
        dest.write_text(json.dumps(result, ensure_ascii=False, indent=2))
        print("done", idx, [x[-1]["free1"] for x in arms], flush=True)


def report():
    entries = [
        json.loads(path.read_text())
        for path in sorted(Path("inventory").glob(prefix + "-*.json"))
    ]
    assert len(entries) == len({r["state"] for r in entries})
    ret = {}
    for label in ("original", "variant"):
        arms = [a["steps"] for g in entries for a in g["arms"] if a["policy"] == label]
        assert len(arms) == 2 * len(entries)
        steps = [s for a in arms for s in a]
        ret[label] = dict(
            n=len(arms),
            free_increased=sum(a[-1]["free1"] > a[0]["free0"] for a in arms),
            space_at_any_step=sum(
                any(s["free1"] > a[0]["free0"] for s in a) for a in arms
            ),
            **{
                k: sum(s[k] for s in steps)
                for k in ("deaths", "gain", "far", "confirmed", "stagnant")
            },
        )
    print(ret)
    ret["pairs"] = entries
    Path(
        "results/space.json" if prefix == "vs" else "results/" + prefix + ".json"
    ).write_text(json.dumps(ret, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    base, m = p.load(".", "round3/adapter.npz")
    mc.mc_controller.BRIDGE_JS = Path("src/mc_bridge.js").resolve()
    while resource_issue(loading=True):
        time.sleep(10)
    with mc.team_runtime.session(["A"], compact=True):
        for arg in sys.argv[1:]:
            while resource_issue():
                time.sleep(10)
            try:
                check(int(arg), base, m)
            except Exception:
                traceback.print_exc()
    report()
