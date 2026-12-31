"""Greedy before/after comparison. No changes to the learner are made here."""

from two56 import *

final_eval = os.getenv("PAIR_STAGE") == "3"


def pair(index, base, model):
    seed = (
        sorted(x for x in Path("seeds").iterdir() if x.name.isdigit())[index]
        if index < 100
        else Path("seeds") / ("fresh-%02d" % (index - 100))
    )
    dest = Path("heldout3" if final_eval else "heldout") / f"pair-{index}.json"
    dest.parent.mkdir(exist_ok=True)
    if dest.exists():
        return
    start = time.monotonic()
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=4) as pool:
        worlds = list(pool.map(lambda i: stack.enter_context(World(seed, i)), range(4)))
        first = worlds[0].start
        for w in worlds:
            compare(w, first)
        mission = Path("mission.txt").read_text().strip()
        start_state = (
            dict(first, pressure56=mc.strategy55.pressure(first, [], "A"))
            if final_eval
            else first
        )
        obs, routes = observation(start_state, mission, [])
        labels = p.display(routes, mc.strategy54.MANEUVER)
        digest = hashlib.sha256(p.fmt(snap(first)).encode()).hexdigest()[:14]
        print("start", index, digest, first["safety"]["tick"], flush=True)
        plans = {}
        reused = {}
        for name, m in [("baseline", None), ("trained", model)]:
            d = p.Decision("minecraft", obs, list(labels), base, m, 1.0)
            chosen, path = d.draw()
            if chosen not in reused:
                reused[chosen] = p.role(
                    labels[chosen], routes, obs, mc.strategy54.MANEUVER, name
                )
            plans[name] = (labels[chosen], reused[chosen])
        groups = ["baseline", "trained", "trained", "baseline"]
        if index % 2:
            groups.reverse()
            groups = groups[1:] + groups[:1]
        jobs = [
            pool.submit(copy_context().run, run_one, w, *plans[tag], obs, 20)
            for w, tag in zip(worlds, groups)
        ]
        results = [f.result() for f in jobs]
        rows = []
        for tag, row in zip(groups, results):
            step = {
                k: row[k]
                for k in (
                    "label",
                    "kind",
                    "score",
                    "deaths",
                    "far",
                    "dist",
                    "gain",
                    "confirmed",
                    "clear",
                    "close",
                    "stagnant",
                    "ok",
                    "move",
                )
            }
            rows.append(dict(group=tag, **step))
        dest.write_text(
            json.dumps(
                dict(digest=digest, tick=first["safety"]["tick"], rows=rows),
                ensure_ascii=False,
                indent=2,
            )
        )
        print(index, [(a["label"][:40], a["score"]) for a in rows], flush=True)


def main():
    base, m = p.load(".", "round3/adapter.npz" if final_eval else "round2/adapter.npz")
    mc.mc_controller.BRIDGE_JS = Path("src/mc_bridge.js").resolve()
    while resource_issue(loading=True):
        time.sleep(10)
    with mc.team_runtime.session(["A"], compact=True):
        for arg in sys.argv[1:]:
            while resource_issue():
                time.sleep(10)
            try:
                pair(int(arg), base, m)
            except Exception as e:
                traceback.print_exc()


if __name__ == "__main__":
    main()
