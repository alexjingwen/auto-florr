"""Offline contrast of reader and overlay changes. Never dispatch game actions."""

import hashlib, sys, collections, random, json, tempfile
from pathlib import Path
import cv2, numpy as np
from env30 import here, guard, root
import word_actor, florr_actor, florr_status, button_actor


def originals():
    lab = here.parent / "link30"
    candidates = [lab / (f + ".png") for f in ("liveA", "liveB", "laterA")]
    candidates += sorted(here.parent.glob("state-*.png"))
    for tag in ["actor-progress/florr", "actor-review"]:
        candidates += sorted((root / "training" / tag).glob("*/after.png"))
    seen = set()
    for f in candidates:
        if not f.exists():
            continue
        state = florr_status.classify(str(f))
        if state not in ["offline", "lost"]:
            continue
        im = cv2.imread(str(f))
        digest = hashlib.sha256(im).digest()
        if digest in seen:
            continue
        control = florr_actor.named_control(im, "ack", state, "确定")
        if control:
            seen.add(digest)
            yield im, control, state


def compare(current, baseline, mode="standard"):
    guard(True)
    c = button_actor.Cursor()
    c.load_weights(str(root / "training/buttons226/cursor.safetensors"))
    c.eval()
    new = word_actor.load(current, expanded=True, wide=mode == "wide")
    old = word_actor.load(baseline)
    r = random.Random(310)
    stats = collections.Counter()
    views = collections.Counter()
    false = collections.Counter()
    # Same set of synthetic starting positions for every reader.
    with tempfile.TemporaryDirectory() as d:
        raw = Path(d) / "view.png"
        pointer = raw.with_suffix(".pointer.png")
        for n, (im, ctrl, state) in enumerate(originals()):
            guard()
            views[state] += 1
            _, x, y, b, h = ctrl
            height, width = im.shape[:2]
            for net, reader in [(old, word_actor), (new, word_actor)]:
                labels = reader.locate(net, im, net.words)
                for k, v in labels.items():
                    if k != "确定" and v[0] >= 0.995:
                        false[net.version, k] += 1
            assert cv2.imwrite(str(raw), im)
            for i in range(6):
                if i < 3:
                    pos = (r.randrange(x, x + b), r.randrange(y, y + h))
                    group = "inside"
                else:
                    pos = (r.randrange(width), r.randrange(height))
                    while x <= pos[0] < x + b and y <= pos[1] < y + h:
                        pos = (r.randrange(width), r.randrange(height))
                    group = "outside"
                marked = im.copy()
                florr_actor.draw_cursor(marked, pos)
                assert cv2.imwrite(str(pointer), marked)
                check = button_actor._text_view(pointer, marked, raw)
                if not np.array_equal(check, im):
                    views["unpaired"] += 1
                for tag, net, reader, pixels in [
                    ("31", old, word_actor, marked),
                    ("31-clean", old, word_actor, check),
                    ("32", new, word_actor, marked),
                    ("32-clean", new, word_actor, check),
                ]:
                    a, _ = reader.action(
                        net, c, pixels, marked, "确定", threshold=0.995
                    )
                    good = (
                        a
                        and x <= pos[0] + a["dx"] < x + b
                        and y <= pos[1] + a["dy"] < y + h
                    )
                    stats[
                        tag, group, "hit" if good else ("wrong" if a else "miss")
                    ] += 1
            if n % 10 == 0:
                print(n, dict(views))
    print("views", views, "off-target proposals", false)
    for k in sorted(stats):
        print(*k, stats[k])
    # Original, unmodified model input. Only the marked view survived.
    for prefix in ("e82ca7807", "37ae2ad5e"):
        for f in (root / "training/actor-reconnect").glob(prefix + "*/sample.json"):
            data = json.loads(f.read_text())
            receipt = data["receipt"]
            pos = [v - receipt[k] for v, k in zip(receipt["cursor"], ["dx", "dy"])]
            im = cv2.imread(str(f.with_name("actor.png")))
            control = florr_actor.visible_button(im, "ack", "offline", "确定")
            if not control:
                print("historical marked only: no eligible control")
                continue
            _, x, y, b, h = control
            for net, reader in [(old, word_actor), (new, word_actor)]:
                a, _ = reader.action(net, c, im, im, "确定", threshold=0.995)
                good = (
                    a
                    and x <= pos[0] + a["dx"] < x + b
                    and y <= pos[1] + a["dy"] < y + h
                )
                print(
                    "historical marked only",
                    net.version,
                    "hit" if good else ("wrong" if a else "miss"),
                )


if __name__ == "__main__":
    compare(*sys.argv[1:])
