from env30 import guard, root
import cv2, numpy as np, random, collections, sys
import glyph_actor, florr_actor, button_actor, florr_status


def evaluate(path):
    guard(True)
    m = glyph_actor.load(path)
    c = button_actor.Cursor()
    c.load_weights(str(root / "training/buttons226/cursor.safetensors"))
    c.eval()
    rng = random.Random(301)
    for f in ["liveA", "liveB", "laterA", "afterB"]:
        im = cv2.imread(f + ".png")
        h, w = im.shape[:2]
        state = florr_status.classify(f + ".png")
        label = "开始" if state == "lobby" else "确定"
        ctrl = florr_actor.named_control(
            im, "enter" if state == "lobby" else "ack", state, label
        )
        if not ctrl:
            continue
        _, x, y, b, d = ctrl
        pts = glyph_actor.locate(m, im, glyph_actor.WORDS)
        print(
            f,
            state,
            "prob",
            {l: round(p[0], 4) for l, p in pts.items()},
            "err",
            np.round([pts[label][1] - x - b / 2, pts[label][2] - y - d / 2], 1),
        )
        results = collections.Counter()
        for i in range(24):
            if i % 6 == 0:
                guard()
            pos = (
                (rng.randrange(x, x + b), rng.randrange(y, y + d))
                if i < 12
                else (rng.randrange(w), rng.randrange(h))
            )
            marked = im.copy()
            florr_actor.draw_cursor(marked, pos)
            cmd, _ = glyph_actor.action(m, c, marked, marked, label)
            ok = (
                cmd
                and x <= pos[0] + cmd["dx"] < x + b
                and y <= pos[1] + cmd["dy"] < y + d
            )
            results[
                ("inside" if i < 12 else "outside")
                + ("_hit" if ok else "_miss" if cmd else "_abstain")
            ] += 1
        print(results)


if __name__ == "__main__":
    evaluate(sys.argv[1])
