import os, json, time
from pathlib import Path
import mlx.core as mx
import visual43 as V
from reward import parse_action, is_idle
from florr_actor import draw_cursor
from team_vision import packet

D = Path(os.environ["D"])
V.RUN = D
mx.set_cache_limit(120 * 2**20)
os.umask(0o077)


def model():
    return V.VisualPolicy(D.parent / "tune43/confirm", True, refined=True)


def get(m, im, point, goal):
    V.guard()
    marked = im.copy()
    draw_cursor(marked, point)
    t = time.monotonic()
    f = m.vision.features(im, marked)
    r = m.decode(*f, goal)
    a = parse_action(next(iter(r.values())))
    return dict(
        goal=goal,
        point=point,
        action=a,
        idle=is_idle(a),
        cmd=packet(a),
        elapsed=round(time.monotonic() - t, 3),
        peak=round(mx.get_peak_memory() / 2**30, 3),
    ), f


def save(p, r):
    with open(p, "a") as f:
        print(json.dumps(r, ensure_ascii=False), file=f)
