"""Hold out complete browser sessions, measure both presence and displacement."""

from env30 import guard, here, mx
import cv2, json, sys, collections
from glyph_actor import locate, load


def validate(model):
    guard(True)
    totals = collections.Counter()
    for folder in ("train", "variety"):
        for r in map(
            json.loads, (here / folder / "scores.jsonl").read_text().splitlines()
        ):
            seed = int(r["key"].split("-")[1])
            if seed not in (3501, 3502, 3503, 4401, 4402, 4403):
                continue
            if r["i"] % 12 == 0:
                guard()
            im = cv2.imread(str(here / folder / (r["key"] + ".png")))
            q = r["goal"]
            cmd = r["cmd"]
            pts = locate(model, im, [q, "飞船"] if r["game"] == "dock" else [q])
            if r["negative"]:
                totals[folder, "false" if pts[q][0] >= 0.97 else "abstain"] += 1
                continue
            if not r["hit"]:
                continue
            x = r["x"] + cmd["dx"]
            y = r["y"] + cmd["dy"]
            desired = [(q, x, y)]
            if cmd["drag"]:
                desired = [("飞船", x, y), (q, x + cmd["drag"][0], y + cmd["drag"][1])]
            ok = all(
                pts[k][0] >= 0.97
                and abs(pts[k][1] - u) < 20
                and abs(pts[k][2] - v) < 20
                for k, u, v in desired
            )
            totals[folder, "good" if ok else "miss"] += 1
    print(totals, round(mx.get_peak_memory() / 2**30, 3))


if __name__ == "__main__":
    for m in sys.argv[1:]:
        print(m, flush=True)
        validate(load(m))
