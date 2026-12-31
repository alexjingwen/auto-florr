from two56 import *
from pathlib import Path
import time, os


def main():
    base, m = p.load(".", "round1/adapter.npz")
    views = []
    cache = {}
    seed = Path("seeds/fresh-00")
    idx = 20
    seq = 2
    for sample, build in enumerate(["baseline", "candidate"]):
        while resource_issue(loading=True):
            time.sleep(5)
        mc.mc_controller.BRIDGE_JS = Path(build).resolve() / "mc_bridge.js"
        with World(seed, 8) as w:
            state = w.start
            obs, routes = observation(
                state,
                "保证生存，尽力带回起距至少10格的原木，以背包实际增加验收。比较可操作性、掉落物和通路。",
                [],
            )
            labels = p.display(routes, mc.strategy54.MANEUVER)
            d = p.Decision("minecraft", obs, list(labels), base, m, 2.45)
            rng = np.random.default_rng(57616 + idx * 709 + seq)
            draws = [d.draw(rng)[0] for _ in range(4)]
            # Compare an actual sampled remote request across transports. No synthetic targets.
            eligible = [
                s
                for s in draws
                if routes.get(labels[s], {}).get("kind") == "gather"
                and state["options"][routes[labels[s]]["index"]]["distance"] >= 10
            ]
            if not eligible:
                raise ValueError("no sampled remote material")
            name = eligible[0]
            r = p.role(labels[name], routes, obs, mc.strategy54.MANEUVER, "round1")
            digest = hashlib.sha256(p.fmt(snap(state)).encode()).hexdigest()[:14]
            if views:
                assert (digest, name) == views[0]
            views.append((digest, name))
            t = time.monotonic()
            w.send("tick unfreeze")
            receipt = mc.verified_interaction(w.bot, state, r)
            elapsed = round(time.monotonic() - t, 2)
            final = w.state()
            cache[build] = dict(
                state=digest,
                choice=name,
                detail=receipt["detail"],
                seconds=elapsed,
                wood=measure(final)["wood"] - measure(state)["wood"],
            )
            print(cache[build], flush=True)
    Path("transport.json").write_text(json.dumps(cache, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
