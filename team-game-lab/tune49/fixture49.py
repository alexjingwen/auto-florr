"""Private, read-only replay. No game code or online client is loaded."""

from pathlib import Path
import os
import secrets
import time
import cv2
import numpy as np
from records49 import read, T, root
from play49 import Run, launch, model, V, DragPolicy, mx
from run44 import draw_cursor, parse_action, packet


class Replay(Run):
    def __init__(self):
        self.dir = T / os.environ.get("TRIAL", "fixture")
        self.dir.mkdir(mode=0o700)
        self.token = "/" + secrets.token_hex(18)
        self.frame = self.dir / "input.png"
        self.verify = True
        self.actors = os.getenv("ACTORS", "A16,R49").split(",")
        self.policy = None
        self.files = {}
        self.jobs = []
        self.pairs = []
        rng = np.random.default_rng(4905)
        old = read(Path(os.environ["PRIOR"]) / "reach.jsonl")
        for r in read(T / "plans.jsonl"):
            if not r["pair"]:
                continue
            base = root / "florr-tier/fixtures" / r["file"]
            im = cv2.imread(str(base))
            h, w = im.shape[:2]
            starts = [
                q["start"]
                for q in old
                if q["case"] == base.name and q["model"] == "replay44-46-16"
            ]
            if not starts:
                starts = rng.integers([1, 1], [w - 1, h - 1], size=(6, 2)).tolist()
            assert len(starts) == 6
            transforms = [(1.0, 0, 0), (0.88, 0.09, 0.04), (0.78, 0.02, 0.15)]
            if os.getenv("STRESS"):
                transforms += [
                    (0.95, 0.04, 0.03),
                    (0.83, 0.16, 0.1),
                    (0.72, 0.19, 0.02),
                    (0.67, 0.29, 0.26),
                    (0.91, 0.01, 0.08),
                ]
            if os.getenv("STRESS") == "new":
                transforms = [
                    (0.69, 0.04, 0.22),
                    (0.76, 0.2, 0.17),
                    (0.86, 0.06, 0.02),
                    (0.93, 0.05, 0.06),
                ]
            for scale, dx, dy in transforms:
                i = len(self.jobs)
                page = f"{i}.html"
                self.files[page] = self.dir / page
                self.files[f"{i}.png"] = base
                self.files[
                    page
                ].write_text(f"""<!doctype html><meta charset="utf-8"><title>离线手势检查</title>
<style>body{{margin:0;overflow:hidden}}canvas{{display:block;touch-action:none}}</style>
<canvas width="{w}" height="{h}"></canvas><script>
const c=document.querySelector('canvas'), ctx=c.getContext('2d'), im=new Image();
im.onload=()=>{{ctx.drawImage(im,{dx * w},{dy * h},{scale * w},{scale * h});c.dataset.ready='yes';}};
im.src='{i}.png';
</script>""")
                self.pairs.append((r["file"], r["pair"], scale, dx * w, dy * h))
                self.jobs.append(
                    dict(
                        page=page,
                        starts=starts[:1]
                        if os.getenv("STRESS")
                        else starts
                        if scale == 1
                        else starts[:2],
                    )
                )

    def step(self, row):
        if self.policy is None:
            from precision44 import Precision
            from learn44 import Candidate

            m = model()
            self.old = Candidate(m, ["replay44-46-16"])
            self.precise = Precision(m)
            self.policy = DragPolicy(m.vision, T / "v4", 4, T / "layout.npz")
            if "R49b" in self.actors:
                self.adaptive = DragPolicy(
                    m.vision, T / "v6", 4, T / "layout.npz", adaptive=True
                )
        V.guard()
        i = row["i"]
        name, pair, scale, dx, dy = self.pairs[i]
        if row.get("op") == "event":
            self.save(
                "events",
                dict(**row, file=name, pair=pair, scale=scale, offset=[dx, dy]),
            )
            return {}
        im = cv2.imread(str(self.frame))
        if not (self.dir / f"{i}.png").exists():
            (self.dir / f"{i}.png").write_bytes(self.frame.read_bytes())
        begin = time.monotonic()
        if row["actor"] == "A16":
            marked = im.copy()
            draw_cursor(marked, row["start"])
            goal = (
                "把" + pair[0] + "拖到" + pair[1]
                if pair[0] != pair[1]
                else "点击" + pair[0]
            )
            raw = self.old.decode(*self.precise.features(im, marked), goal)
            cmd = packet(parse_action(raw["replay44-46-16"]))
        else:
            policy = self.adaptive if row["actor"] == "R49b" else self.policy
            cmd = policy.infer(im, row["start"], *pair)
        self.save(
            "steps",
            dict(
                **row,
                cmd=cmd,
                sec=time.monotonic() - begin,
                peak=mx.get_peak_memory() / 2**30,
            ),
        )
        return cmd


if __name__ == "__main__":
    launch(Replay(), "fixture49.mjs")
