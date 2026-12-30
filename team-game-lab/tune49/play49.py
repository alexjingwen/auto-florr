"""Loopback-only experiment. Collect actual browser input and state transitions."""

import hashlib
import os
import subprocess
import secrets
import json
import time
import threading
import mimetypes
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import cv2
from records49 import T, root
from policy49 import DragPolicy, mx
from run44 import model, V
import route38

CODE = Path(__file__).resolve().parent
APP = Path(os.environ["APP"])


class Run:
    def __init__(self):
        self.dir = T / os.environ.get("TRIAL", "browser")
        self.dir.mkdir(mode=0o700)
        self.token = "/" + secrets.token_hex(18)
        self.frame = self.dir / "input.png"
        self.count = 0
        self.plans = {}
        self.verify = os.getenv("VERIFY") == "1"
        self.policy = None
        self.actors = os.getenv("ACTORS", "A16,R49" if self.verify else "pilot").split(
            ","
        )
        board = root / "link29/board"
        self.files = {"dock.html": APP / "ego/games-local/dock.html"}
        for name in [
            "index.html",
            "ui.mjs",
            "puzzles.json",
            "node_modules/chess.js/dist/esm/chess.js",
        ]:
            self.files[name] = board / name
        self.jobs = []
        puzzles = json.loads((board / "puzzles.json").read_text())
        for i in range(int(os.getenv("N", "8"))):
            task = int(os.environ.get("FIRST", "440")) + i
            self.jobs.extend(
                [
                    dict(
                        page="index.html?i=" + str(task),
                        kind="chess",
                        goal=puzzles[task]["goal"],
                    ),
                    dict(page="dock.html", kind="dock", goal="将飞船停靠在港口"),
                ]
            )

    def save(self, name, entry):
        with (self.dir / (name + ".jsonl")).open("a") as f:
            print(json.dumps(entry, ensure_ascii=False), file=f)

    def step(self, row):
        if self.policy is None:
            from precision44 import Precision
            from learn44 import Candidate

            m = model()
            self.old = Candidate(m, ["replay44-46-16"])
            self.precise = Precision(m)
            self.policy = DragPolicy(
                m.vision,
                T / "v4",
                4 if self.verify else 8,
                T / "layout.npz" if self.verify else None,
            )
            if "R49b" in self.actors:
                self.adaptive = DragPolicy(
                    m.vision, T / "v6", 4, T / "layout.npz", adaptive=True
                )
        V.guard()
        i = row["i"]
        if row.get("op") == "event":
            self.save("events", row)
            return {}
        path = self.dir / f"{self.count}.png"
        self.frame.replace(path)
        self.count += 1
        im = cv2.imread(str(path))
        task = self.jobs[i]
        if row["step"] == 0:
            prompt = (
                "任务："
                + task["goal"]
                + "。你是游戏指挥。任务已经指定了源对象与目的对象，不需要另解棋局。把任务拆成来源名称和目标名称，必须逐字复制原词。不用方位、坐标或解释，输出来源|目的。若任务没有指定两个物体，输出等待。可用名词："
                + "、".join(self.policy.meta["labels"])
            )
            key = hashlib.sha256(path.read_bytes()).hexdigest()
            if i in self.plans:
                first, q = self.plans[i]
                if key != first:
                    raise ValueError("initial screenshot mismatch")
            else:
                q = route38.ask(path.read_bytes(), prompt, 32)
                self.plans[i] = (key, q)
            self.pair = q["answer"].strip().split("|")
            self.save(
                "plans",
                dict(i=i, goal=task["goal"], digest=key, actor=row["actor"], **q),
            )
        begin = time.monotonic()
        pair = tuple(n.strip() for n in self.pair) if len(self.pair) == 2 else ("", "")
        if row["actor"] == "A16":
            from run44 import draw_cursor, parse_action, packet

            marked = im.copy()
            draw_cursor(marked, row["start"])
            raw = self.old.decode(
                *self.precise.features(im, marked),
                "把" + pair[0] + "拖到" + pair[1] if all(pair) else "等待",
            )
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


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, data, mime):
        self.send_response(200)
        self.send_header("Content-type", mime)
        self.send_header("Content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        r = self.server.run
        path = self.path.split("?")[0]
        if not path.startswith(r.token + "/"):
            return self.send_error(404)
        target = r.files.get(path[len(r.token) + 1 :])
        if not target:
            return self.send_error(404)
        payload = target.read_bytes()
        if target.name == "dock.html" and r.verify:
            idx = int(self.path.split("=")[-1])
            seed = (
                "<script>{let v="
                + str(idx + 4931)
                + ";Math.random=()=>((v=(Math.imul(v,1664525)+1013904223)>>>0)/4294967296);}</script>"
            )
            payload = payload.replace(b"<script>", seed.encode() + b"<script>", 1)
        self.reply(payload, mimetypes.guess_type(str(target))[0] or "text/plain")

    def do_POST(self):
        if self.path != self.server.run.token:
            return self.send_error(404)
        row = json.loads(self.rfile.read(int(self.headers["content-length"])))
        self.reply(
            json.dumps(
                self.server.worker.submit(self.server.run.step, row).result()
            ).encode(),
            "application/json",
        )


def launch(run, script="play49.mjs"):
    with (
        ThreadPoolExecutor(1) as pool,
        ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server,
    ):
        server.run = run
        server.worker = pool
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cfg = dict(
            actors=run.actors,
            url=f"http://127.0.0.1:{server.server_port}" + run.token,
            jobs=run.jobs,
            frame=str(run.frame),
            engine=(APP / "ego/adaptive.mjs").as_uri(),
        )
        src = (
            (CODE / script)
            .read_text()
            .replace("/*RASTER*/", (CODE.parent / "tune48/raster48.mjs").read_text())
        )
        try:
            subprocess.run(
                ["ego-browser", "nodejs"],
                input="const cfg=" + json.dumps(cfg) + ";\n" + src,
                text=True,
                check=True,
            )
        finally:
            server.shutdown()


if __name__ == "__main__":
    launch(Run())
