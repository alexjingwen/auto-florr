from run44 import D, model, save, get
import cv2
import numpy as np
import sys, os
import mc_controller as M


def summarize(s):
    return {
        k: s[k]
        for k in (
            "pos",
            "gameMode",
            "life",
            "health",
            "safety",
            "cursor",
            "inventory",
            "yaw",
            "pitch",
            "held",
        )
    }


from commander44 import advice


def play(name, m, n):
    out = D / name
    out.mkdir()
    bot = M.start(username=os.environ["MC_TEST_PLAYER"], survival=True)
    bot.continuous = True
    try:
        prev = []
        for i in range(n):
            file = out / f"{i}.png"
            v = bot.render_view(file)
            assert v["mode"] == "offscreen"
            s = summarize(v["state"])
            if i == 0:
                print(s, flush=True)
                start = s["inventory"]
            save(out / "snapshots.jsonl", s)
            if (
                s["health"] < 16
                or s["life"]
                or s["safety"]["enemy"]
                or s["gameMode"] != "survival"
            ):
                print("stop", s)
                break
            im = cv2.imread(str(file))
            q = advice(im, v["state"], prev)
            if not q["answer"]:
                break
            point = [im.shape[1] // 2, im.shape[0] // 2]
            r, f = get(m, im, point, q["answer"])
            fresh = bot._request({"type": "risk"})["data"]
            if fresh["health"] < 16 or fresh["safety"]["enemy"] or fresh["life"]:
                save(out / "stop.jsonl", fresh)
                print("stop", fresh)
                break
            bot.apply(r["action"])
            a = summarize(bot._request({"type": "state"})["data"])
            r.update(i=i, before=s, after=a, receipt=bot.last_input, q=q)
            save(out / "events.jsonl", r)
            np.savez(out / f"{i}.npz", off=f[0], conf=f[1], z=f[2])
            prev = (
                prev
                + [
                    (
                        q["answer"],
                        s["cursor"],
                        a["cursor"],
                        a["held"],
                        round(
                            float(
                                np.linalg.norm(
                                    np.array(list(a["pos"].values()))
                                    - np.array(list(s["pos"].values()))
                                )
                            ),
                            1,
                        ),
                    )
                ]
            )[-5:]
            print(
                i,
                q["answer"],
                s["cursor"],
                r["cmd"],
                bot.last_input.get("ignored"),
                a["health"],
                a["inventory"],
                flush=True,
            )
            if a["inventory"] != start:
                break
    finally:
        bot.stop()


if __name__ == "__main__":
    from learn44 import Candidate

    if os.getenv("SHORT_GOAL") == "1":
        from recovery44 import short_advice as advice

    m = model()
    play(
        sys.argv[1],
        Candidate(m, [sys.argv[3]]) if len(sys.argv) > 3 else m,
        int(sys.argv[2]),
    )
