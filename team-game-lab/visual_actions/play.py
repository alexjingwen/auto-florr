import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np

root = Path.home() / ".dsh/team-game"
sys.path.insert(0, str(root / "app"))
import florr_actor

here = Path(__file__).resolve().parent
os.chdir(here)
arena = here.parent / "prompts/publish/team-game-lab/pointer_lab/arena.html"
if not arena.exists():
    arena = here.parent / "pointer_lab/arena.html"
files = {
    "arena.html": arena,
    **{
        g + ".html": root / "app/ego/games-local" / (g + ".html")
        for g in ["target", "dock", "mine"]
    },
}
for name in [
    "index.html",
    "ui.mjs",
    "node_modules/chess.js/dist/esm/chess.js",
    "puzzles.json",
    "line.json",
]:
    files[name] = here / "board" / name
for name in [
    "index.html",
    "main.mjs",
    "node_modules/@lichess-org/chessground/dist/chessground.min.js",
    "node_modules/@lichess-org/chessground/assets/chessground.base.css",
]:
    files["ground/" + name] = here / "board" / "ground" / name


def explore(im, task):
    # Proposals from visible objects only. No DOM, game positions or pixel palette.
    hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
    val = hsv[:, :, 2].astype(float)
    sat = hsv[:, :, 1].astype(float)
    mask = np.uint8((val > 155) & (sat > 65)) * 255
    if task == "mine":
        mask = np.uint8(val > np.median(val) + 20) * 255

    def blobs(m):
        return [
            r
            for r in cv2.connectedComponentsWithStats(m)[2][1:]
            if 28 < r[2] < 145 and 28 < r[3] < 145 and 0.55 < r[2] / r[3] < 1.8
        ]

    def center(r):
        return [int(r[0] + r[2] // 2), int(r[1] + r[3] // 2)]

    parts = blobs(mask)
    if task in ("dock", "harbor"):
        # Find a filled movable object and a separate highlighted destination.
        if task == "dock":
            solid = sorted(parts, key=lambda r: -r[4])
            rings = blobs(cv2.dilate(mask, np.ones((9, 9), np.uint8)))
            if solid and rings:
                start = center(solid[0])
                ends = [
                    r
                    for r in rings
                    if np.linalg.norm(np.subtract(center(r), start)) > 50
                ]
                if ends:
                    return start, center(max(ends, key=lambda r: r[2] * r[3]))
        else:
            white = blobs(np.uint8((val > 225) & (sat < 40)) * 255)
            if white and parts:
                return center(max(white, key=lambda r: r[4])), center(
                    max(parts, key=lambda r: r[4])
                )
        return None, None
    if not parts:
        return None, None
    if task == "mine":
        return center(parts[np.random.randint(len(parts))]), None
    return center(max(parts, key=lambda r: r[4])), None


def run(tag, games, policy=None, ground=False, line=False):
    if not re.fullmatch("[a-zA-Z0-9_-]+", tag):
        raise ValueError("Use a new local run name")
    chess = games[0][0] == "chess"
    if chess:
        puzzles = json.loads(
            (here / "board" / ("line.json" if line else "puzzles.json")).read_text()
        )
        if line and (policy is None or ground):
            raise ValueError("Continuous line is actor-only on canvas")
    folder = here / tag
    folder.mkdir(mode=0o700, exist_ok=False)
    token = secrets.token_hex(18)
    pending = {}

    class API(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, b, typ):
            self.send_response(200)
            self.send_header("Content-type", typ)
            self.send_header("Content-length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            f = files.get(self.path.split("?")[0][1:])
            if not f:
                return self.send_error(404)
            self.reply(
                f.read_bytes(),
                {
                    ".css": "text/css",
                    ".js": "text/javascript",
                    ".mjs": "text/javascript",
                    ".json": "application/json",
                }.get(f.suffix, "text/html; charset=utf-8"),
            )

        def do_POST(self):
            if self.path != "/" + token:
                return self.send_error(403)
            try:
                req = json.loads(
                    self.rfile.read(min(4096, int(self.headers["Content-Length"])))
                )
                key = req["key"]
                game = req["game"]
                if ground:
                    req["renderer"] = "ground"
                if line:
                    req["renderer"] = "line"
                assert re.fullmatch("[a-z]+-[0-9]+-[0-9]+", key)
                if req["op"] == "observe":
                    if (here / "STOP").exists() or shutil.disk_usage(
                        "."
                    ).free < 95 * 2**30:
                        raise RuntimeError("budget")
                    im = cv2.imread(str(folder / (key + ".png")))
                    assert im.shape[:2] == (req["h"], req["w"]), (im.shape, req)
                    x, y = req["x"], req["y"]
                    marked = im.copy()
                    florr_actor.draw_cursor(marked, (x, y))
                    started = time.monotonic()
                    if chess:
                        req["goal"] = puzzles[req["i"]]["goal"]
                    if policy is None:
                        if chess:
                            from chess_demo import aim

                            assert req["i"] < 440
                            a, b = aim(im, req["goal"])
                            if a is not None:
                                a, b = list(map(int, a)), list(map(int, b))
                        else:
                            a, b = explore(im, game)
                        cmd = (
                            dict(act=False)
                            if a is None
                            else dict(
                                act=True,
                                dx=a[0] - x,
                                dy=a[1] - y,
                                drag=[b[0] - a[0], b[1] - a[1]] if b else None,
                            )
                        )
                    else:
                        cmd = policy(im, marked, req["goal"] if chess else game)
                    pending[key] = dict(
                        req, cmd=cmd, ms=round(1000 * (time.monotonic() - started), 1)
                    )
                else:
                    row = pending.pop(key)
                    row.update(req)
                    if chess:
                        case = puzzles[row["i"]]
                        assert row["before"]["fen"] == case["fen"]
                        row["hit"] = (
                            req["sent"]
                            and row["after"]["method"] == row["how"]
                            and row["after"]["status"] == "success"
                            and row["after"]["fen"] == case["nextFen"]
                        )
                    else:
                        row["negative"] = int(key.split("-")[1]) % 100 == 90
                        row["hit"] = (
                            req["sent"]
                            and req["after"]["score"] == req["before"]["score"] + 1
                        )
                    with (folder / "scores.jsonl").open("a") as log:
                        print(json.dumps(row), file=log)
                    cmd = {}
                self.reply(json.dumps(cmd).encode(), "application/json")
            except Exception:
                import traceback

                traceback.print_exc()
                self.send_error(500)

    with ThreadingHTTPServer(("127.0.0.1", 0), API) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cfg = dict(
            root="http://127.0.0.1:" + str(server.server_port),
            token=token,
            dir=str(folder),
            games=games,
            ground=ground,
            line=line,
        )
        script = (
            "const cfg="
            + json.dumps(cfg)
            + ";\n"
            + Path("chess.mjs" if chess else "bridge.mjs").read_text()
        )
        try:
            subprocess.run(
                [str(Path.home() / ".local/bin/ego-browser"), "nodejs"],
                input=script,
                text=True,
                check=True,
            )
        finally:
            server.shutdown()


if __name__ == "__main__":
    run(sys.argv[1], json.loads(sys.argv[2]))
