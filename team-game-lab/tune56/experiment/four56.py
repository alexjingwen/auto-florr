"""One additional pre-registered pass after measuring actual failures. Use the context presentation."""

import sys

sys.path.insert(0, "final56")
import policy56, team_mc
from trials56 import *
from reward56 import score
import retrieve56

assert mc is team_mc and p is policy56
third = True
parent = "round3"


def observation(state, mission, prior):
    state = dict(state, pressure56=mc.strategy55.pressure(state, [], "A"))
    _, routes = data(state)
    kb = retrieve56.library({"A": state}, [], mission)
    obs = p.describe(
        state,
        mission,
        mc.passages(state),
        mc.stock_counts(state),
        mc.strategy55.offer_table(state),
        kb,
        prior,
    )
    return obs, routes


def two(idx, seq, base, model, split, n=4):
    key = "v" + f"{idx:02d}-{seq:02d}"
    dest = Path("fourth") / (key + ".npz")
    if dest.exists():
        return
    start = time.monotonic()
    seed = (
        sorted(x for x in Path("seeds").iterdir() if x.name.isdigit())[idx % 100]
        if idx < 10 or idx >= 100
        else Path("seeds") / json.loads(Path("family.json").read_text())[str(idx)]
    )
    print("begin", key, time.strftime("%T"), flush=True)
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=n) as pool:
        worlds = list(pool.map(lambda i: stack.enter_context(World(seed, i)), range(n)))
        first = worlds[0].start
        for w in worlds:
            compare(w, first)
        danger = first["safety"]["night"]
        horizon = 16 if danger else 14
        mission = Path("mission.txt").read_text().strip()
        if seq % 3 == 1:
            mission = "生存优先。活到次日，避免重生后反复受袭。评估脱离险区、地形掩护、补给和装备的实际效果。"
        if seq % 3 == 2:
            mission = "保证生存，尽力带回起距至少10格的原木，以背包实际增加验收。比较可操作性、掉落物和通路。"
        if third and seq % 3 == 0:
            mission += " 核实合成后成品实际净增、材料去向及空格，比较能为防具、工具升级提供实际进展的方案。"
        temp = 2.45 if seq % 2 == 0 else 3.0
        rng = np.random.default_rng((224055) + idx * 709 + seq)
        obs, routes = observation(first, mission, [])
        labels = p.display(routes, mc.strategy54.MANEUVER)
        d = p.Decision("minecraft", obs, list(labels), base, model, temp)
        draws = [d.draw(rng) for _ in worlds]
        unique = list(dict.fromkeys(x[0] for x in draws))
        role = {
            name: p.role(labels[name], routes, obs, mc.strategy54.MANEUVER, parent)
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

        def execute(tasks):
            futures = [
                pool.submit(copy_context().run, run_one, *t, horizon) for t in tasks
            ]
            return [f.result() for f in futures]

        one = execute(
            [(w, labels[s], role[s], obs) for w, (s, _) in zip(worlds, draws)]
        )
        tasks = []
        all_paths = []
        for j, (w, row) in enumerate(zip(worlds, one)):
            tick = w.query()
            row["span"] = (tick - first["safety"]["tick"]) % 24000
            w.view = w.bot.render_view(w.dir / "v.png")
            w.start = w.view["state"]
            w.start["safety"]["tick"] = tick
            if w.start["life"] != row["end"]["life"]:
                raise ValueError("unsampled change in life")
            prior = [
                [
                    row["label"][:46],
                    row["ok"],
                    row["detail"][:60],
                    row["gain"],
                    row["move"],
                ]
            ]
            obs2, routes2 = observation(w.start, mission, prior)
            cmd = p.display(routes2, mc.strategy54.MANEUVER)
            nxt = p.Decision("minecraft", obs2, list(cmd), base, model, temp)
            selected, path = nxt.draw(rng)
            initial, seq1 = draws[j]
            # Distinct states must never merge even when their generated prefixes agree.
            for h, node in nxt.cache.items():
                d.cache[("second", j) + h] = node
            all_paths.append(
                (
                    initial + " → " + selected,
                    seq1 + [(("second", j) + h, v) for h, v in path],
                )
            )
            action = p.role(
                cmd[selected], routes2, obs2, mc.strategy54.MANEUVER, parent
            )
            tasks.append((w, cmd[selected], action, obs2))
        print("follow", key, [x[1][:32] for x in tasks], flush=True)
        sub = execute(tasks)
        results = []
        for j, (w, row, follow) in enumerate(zip(worlds, one, sub)):
            follow["span"] = (w.query() - w.start["safety"]["tick"]) % 24000
            pair = dict(
                parts=[row, follow],
                label=all_paths[j][0],
                start=row["start"],
                end=follow["end"],
            )
            for k in ("span", "deaths", "gain", "actions", "urgent", "move"):
                pair[k] = row[k] + follow[k]
            for k in ("close", "clear", "confirmed", "far", "stagnant"):
                pair[k] = row[k] or follow[k]
            pair["score"] = score(pair)
            results.append(pair)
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
        store(
            dest,
            d,
            all_paths,
            rewards,
            "minecraft",
            split,
            dict(
                key=key,
                digest=digest,
                tick=first["safety"]["tick"],
                night=danger,
                horizon=2 * horizon,
                unique=len(set(x[0] for x in all_paths)),
                results=results,
            ),
        )


def main():
    base, model = p.load(".", parent + "/adapter.npz")
    mc.mc_controller.BRIDGE_JS = Path("final56/mc_bridge.js").resolve()
    tasks = [tuple(map(int, x.split(","))) for x in sys.argv[1:]]
    while resource_issue(loading=True):
        time.sleep(10)
    with mc.team_runtime.session(["A"], compact=True):
        for idx, seq in tasks:
            if Path("stop_trials").exists() or time.time() > float(
                os.getenv("DEADLINE", "inf")
            ):
                break
            while resource_issue():
                time.sleep(10)
            try:
                two(
                    idx,
                    seq,
                    base,
                    model,
                    "dev" if idx in (4, 5, 7, 25, 127) else "train",
                )
            except Exception as e:
                traceback.print_exc()


if __name__ == "__main__":
    main()
