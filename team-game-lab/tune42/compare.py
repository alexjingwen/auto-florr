"""Pair two local heads on one screenshot, prompt and starting pointer. Score after dispatch."""

import collections, json, os, secrets, sys, subprocess, threading, base64, shutil, tempfile
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from concurrent.futures import ThreadPoolExecutor
import cv2
import mlx.core as mx

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
ROOT = Path.home() / ".dsh/team-game"
APP = Path(os.environ.get("DIR", LAB)).resolve()
sys.path[:0] = [str(APP), str(ROOT / "lumine2"), str(LAB / "reward_lab")]
import button_actor, florr_actor, act_server, compact_act_server as C
from hit_reward import click_reward
from team_vision import packet

DATA = Path(sys.argv[1]).resolve()
rows = json.loads((DATA / "cases.json").read_text())
cases = [(i, r[0], r[1][0] if r[1] else "确定", r[1]) for i, r in enumerate(rows)]
cases += [
    (i, "mismatch", "开始" if label == "确定" else "确定", None)
    for i, _, label, box in cases
    if box
]
token = "/" + secrets.token_hex(18)
scores = collections.Counter()
folder = ROOT / "training/tune41"
mx.set_cache_limit(160 * 1024**2)
C.check_memory(loading=True)
worker = ThreadPoolExecutor(max_workers=1)
worker.submit(act_server.load_model).result()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, data, mime="application/json"):
        self.send_response(200)
        self.send_header("Content-type", mime)
        self.send_header("Content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if (
            not self.path.startswith(token + "/")
            or not self.path.split("/")[-1].isdigit()
        ):
            return self.send_error(404)
        i = int(self.path.split("/")[-1])
        if i >= len(cases):
            return self.send_error(404)
        image = base64.b64encode(
            (DATA / "frames" / f"{cases[i][0]}.png").read_bytes()
        ).decode()
        self.reply(
            (
                "<body style='margin:0;display:grid;place-items:center;overflow:hidden;height:100vh;background:#111'><img draggable=false src='data:image/png;base64,"
                + image
                + "'><script>window.receipts=[];addEventListener('click',e=>{let b=document.images[0].getBoundingClientRect();receipts.push([e.clientX-b.left,e.clientY-b.top,e.isTrusted]);})</script>"
            ).encode(),
            "text/html",
        )

    def do_POST(self):
        if self.path != token:
            return self.send_error(403)
        req = json.loads(self.rfile.read(int(self.headers["content-length"])))
        i = req["i"]
        _, state, label, box = cases[i]
        if req["op"] == "infer":
            C.check_memory()
            image = cv2.imread(str(path / "frame.png"))
            marked = image.copy()
            florr_actor.draw_cursor(marked, req["start"])
            commands = {}
            for name, d in models.items():
                action, _ = worker.submit(
                    button_actor.trained_menu,
                    act_server.MODEL.vision_tower,
                    image,
                    marked,
                    label,
                    d,
                ).result()
                commands[name] = packet(action)
            return self.reply(json.dumps(commands).encode())
        events = req["events"]
        bounds = None
        if box:
            _, x, y, w, h = box
            bounds = (x, y, x + w - 1, y + h - 1)
        if req["sent"] and (len(events) != 1 or not events[0][2]):
            reward = -1.5
        elif not req["sent"] and events:
            reward = -1.5
        else:
            reward = click_reward(events[0][:2] if events else None, bounds)
        scores[req["model"], state, reward == 1] += 1
        print(json.dumps(dict(**req, state=state, reward=reward)), file=log, flush=True)
        self.reply(b"{}")


with tempfile.TemporaryDirectory() as tmp, open("paired.jsonl", "x") as log:
    path = Path(tmp)
    models = {}
    for name, file in zip(["previous", "region"], sys.argv[2:], strict=True):
        d = path / name
        d.mkdir()
        for f in (
            "menu.safetensors",
            "offset.safetensors",
            "cursor36.safetensors",
            "gestures.json",
            "gestures.safetensors",
        ):
            shutil.copyfile(folder / f, d / f)
        shutil.copyfile(file, d / "local.safetensors")
        models[name] = d
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cfg = dict(
            engine=(APP / "ego/adaptive.mjs").as_uri(),
            dir=str(path),
            url="http://127.0.0.1:" + str(server.server_port) + token,
            n=len(cases),
        )
        subprocess.run(
            [Path.home() / ".local/bin/ego-browser", "nodejs"],
            input="const cfg="
            + json.dumps(cfg)
            + ";\n"
            + (HERE / "compare.mjs").read_text(),
            text=True,
            check=True,
        )
        server.shutdown()
print(scores)
