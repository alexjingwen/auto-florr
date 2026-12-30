"""Score actual browser events, not proposed coordinates. One worker for all models."""

import os, sys, json, time, threading, subprocess, secrets
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import cv2, numpy as np
import mlx.core as mx

RUN = Path.cwd()
CODE = Path(__file__).resolve().parent
LAB = CODE.parent
APP = Path(os.environ.get("DIR", LAB)).resolve()
confirm = "--confirm" in sys.argv
sequence = confirm or "--sequence" in sys.argv
visual = "--visual" in sys.argv or sequence
if visual:
    from visual43 import VisualPolicy
else:
    from eval43 import decoder, TAGS
from paths34 import guard
from reward import parse_action, is_idle
from team_vision import packet
from florr_actor import draw_cursor

goals = {
    "lights": "用方向键移动蓝框，亮灯时按空格关灯。只按一次键。",
    "target": "点击画面上的青色圆形目标得分。",
    "dock": "把飞船拖到港口里再松开。",
    "mine": "单击一个未翻开的格子，避免触雷。",
}
games = list(goals) + ["forge", "fleet", "raid"]
direct = "--direct" in sys.argv
tags = (
    ["vision43", "cautious43"]
    if visual
    else ["spatial43", "careful43"]
    if direct
    else ["base", *TAGS]
)
token = "/" + secrets.token_hex(18)
if sequence:
    goals.update(
        lights="方向键操控蓝框，移动到亮着的灯上按空格熄灯。",
        mine="扫雷：选择还没揭开的一个安全格，点一下。",
        target="找一个青色靶子，单击它。",
        dock="用鼠标把飞船送到港口，完成停靠。",
    )
    games.append("cabinet")
    tags = ["vision43", "transfer43"] if confirm else ["vision43", "seq43", "safe43"]
plans = []
for i in list(range(4)) + [6, 7] if sequence else range(8):
    for j, g in enumerate(games):
        plans.append(
            dict(
                game=g,
                stage=i if i < 6 else 18 + i - 6,
                seed=(4397200 if confirm else 4389300 if sequence else 4312450)
                + i * 37
                + j,
                wait=i >= 6,
            )
        )


def infer(i, start, word):
    guard()
    r = plans[i]
    if r["game"] in goals:
        prompt = "先观察画面，保持静止，不要输入。" if r["wait"] else goals[r["game"]]
    else:
        prompt = f"找到「{word}」并单击，找不到就保持静止。"
    if sequence:
        if r["game"] not in goals:
            prompt = f"请按「{word}」。没有同名按钮时不要操作。"
        elif r["wait"]:
            prompt = "等待下一回合，当前不操作。"
    img = cv2.imread(str(RUN / "view.png"))
    if not sequence:
        assert cv2.imwrite(str(RUN / "original.png"), img)
    draw_cursor(img, start)
    path = RUN / f"game{i}.png"
    assert cv2.imwrite(str(path), img)
    t = time.monotonic()
    predictions = policy.run(str(path), prompt)
    commands = {}
    for name, raw in predictions.items():
        try:
            a = parse_action(raw)
            cmd = packet(a)
            status = "idle" if is_idle(a) else "input" if cmd else "invalid"
        except ValueError:
            status, cmd = "invalid", None
        commands[name] = dict(status=status, cmd=cmd)
    print(
        json.dumps(
            dict(
                i=i,
                prompt=prompt,
                raw=predictions,
                elapsed=time.monotonic() - t,
                peak=mx.get_peak_memory() / 2**30,
            ),
            ensure_ascii=False,
        ),
        file=trace,
        flush=True,
    )
    return commands


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, obj, mime="application/json"):
        data = obj.encode() if isinstance(obj, str) else json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-type", mime)
        self.send_header("Content-length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        if not path.startswith(token + "/") or not path.split("/")[-1].isdigit():
            return self.send_error(404)
        i = int(path.split("/")[-1])
        if i >= len(plans):
            return self.send_error(404)
        g = plans[i]["game"]
        f = (
            APP / "ego/games-local" / f"{g}.html"
            if g in goals
            else LAB / "panel_lab/panels.html"
        )
        # Same shuffled game for each arm. No change to rules, targets or input.
        html = f.read_text()
        seed = """<script>{let v=SEED;Math.random=()=>((v=(Math.imul(v,1664525)+1013904223)>>>0)/4294967296);}</script>""".replace(
            "SEED", str(plans[i]["seed"])
        )
        self.reply(
            html.replace("<script>", seed + "<script>", 1), "text/html; charset=utf-8"
        )

    def do_POST(self):
        if self.path != token:
            return self.send_error(403)
        r = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if r["op"] == "pin":
            import shutil

            shutil.copyfile(RUN / "view.png", RUN / "original.png")
            self.reply({})
        elif r["op"] == "compare":
            a, b = [
                cv2.imread(str(RUN / name)) for name in ("original.png", "view.png")
            ]
            err = cv2.absdiff(a, b)
            self.reply(
                dict(
                    maximum=int(err.max()),
                    changed=int(np.count_nonzero(err)),
                    fraction=float((err > 0).mean()),
                )
            )
        elif r["op"] == "infer":
            self.reply(worker.submit(infer, r["i"], r["start"], r.get("word")).result())
        else:
            print(json.dumps(r, ensure_ascii=False), file=events, flush=True)
            self.reply({})


if __name__ == "__main__":
    os.umask(0o077)
    with (
        ThreadPoolExecutor(max_workers=1) as worker,
        (RUN / "trace.jsonl").open("x") as trace,
        (RUN / "events.jsonl").open("x") as events,
    ):
        if visual:
            policy = worker.submit(VisualPolicy, RUN, sequence, None, confirm).result()
        elif direct:
            from packet43 import Direct

            policy = worker.submit(Direct, RUN.parent).result()
        else:
            policy = worker.submit(decoder, RUN, tags).result()
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            cfg = dict(
                only=os.environ.get("ONLY_GAME"),
                engine=(APP / "ego/adaptive.mjs").as_uri(),
                frame=str(RUN / "view.png"),
                url="http://127.0.0.1:" + str(server.server_port) + token,
                plans=plans,
                tags=tags,
            )
            try:
                subprocess.run(
                    [Path.home() / ".local/bin/ego-browser", "nodejs"],
                    input="const cfg="
                    + json.dumps(cfg)
                    + ";\n"
                    + (
                        CODE / ("sequence.mjs" if sequence else "games.mjs")
                    ).read_text(),
                    text=True,
                    check=True,
                )
            finally:
                server.shutdown()
