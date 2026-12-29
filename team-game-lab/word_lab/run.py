"""Only full images and words reach the policy. State checks are downstream."""

import json, sys, os, time, re, secrets, threading, subprocess, shutil
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import cv2

base = Path(__file__).resolve().parent
os.chdir(base)
sys.path.append(str(Path.home() / ".dsh/team-game/app"))
import florr_actor


def run(tag, games, policy=None, engine=None, variant="normal"):
    if not re.fullmatch("[a-z0-9_-]+", tag):
        raise ValueError(tag)
    dest = base / tag
    dest.mkdir(mode=0o700)
    token = secrets.token_hex(18)
    seen = {}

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
            page = self.path.split("?")[0]
            if page not in ("/arena.html", "/festival.html"):
                return self.send_error(404)
            self.reply((base / page[1:]).read_bytes(), "text/html; charset=utf-8")

        def do_POST(self):
            if self.path != "/" + token:
                return self.send_error(403)
            try:
                r = json.loads(
                    self.rfile.read(min(4096, int(self.headers["Content-Length"])))
                )
                key = r["key"]
                if not re.fullmatch("[a-z]+-[0-9]+-[0-9]+", key):
                    raise ValueError(key)
                if r["op"] == "observe":
                    if (base / "STOP").exists() or shutil.disk_usage(
                        base
                    ).free < 95 * 2**30:
                        raise RuntimeError("budget")
                    im = cv2.imread(str(dest / (key + ".png")))
                    if im.shape[:2] != (r["h"], r["w"]):
                        raise RuntimeError("unexpected resolution")
                    x, y = r["x"], r["y"]
                    t = time.monotonic()
                    if policy is None:
                        if variant == "first":
                            from demo import aim

                            a, b = aim(im, r["goal"])
                        else:
                            from demo2 import aim

                            a, b = aim(
                                im, r["goal"], r["game"] == "dock", variant == "wide"
                            )
                        cmd = (
                            {"act": False}
                            if a is None
                            else dict(
                                act=True,
                                dx=int(a[0]) - x,
                                dy=int(a[1]) - y,
                                drag=[int(b[0] - a[0]), int(b[1] - a[1])]
                                if b is not None
                                else None,
                            )
                        )
                    else:
                        if "demo" in sys.modules or "demo2" in sys.modules:
                            raise RuntimeError("Demonstrator loaded")
                        marked = im.copy()
                        florr_actor.draw_cursor(marked, (x, y))
                        cmd = policy(im, marked, r["goal"], r["game"] == "dock")
                    seen[key] = dict(
                        r, cmd=cmd, ms=round(1000 * (time.monotonic() - t), 1)
                    )
                elif r["op"] == "result":
                    row = seen.pop(key)
                    before, after = r["before"], r["after"]
                    if (
                        before["round"] != after["round"]
                        or str(row["i"]) != before["round"]
                        or before["goal"] != row["goal"]
                    ):
                        raise ValueError("frame mismatch")
                    row.update(r)
                    row["negative"] = row["i"] % 6 == 5
                    row["hit"] = (
                        r["sent"]
                        and after["method"]
                        == ("drag" if row["game"] == "dock" else "click")
                        and after["status"] == "success"
                        and int(after["score"]) == int(before["score"]) + 1
                    )
                    if row["hit"] and row["negative"]:
                        raise RuntimeError("unexpected success")
                    with (dest / "scores.jsonl").open("a") as f:
                        print(json.dumps(row, ensure_ascii=False), file=f)
                    cmd = {}
                else:
                    raise ValueError("unknown op")
                self.reply(json.dumps(cmd).encode(), "application/json")
            except Exception:
                import traceback

                traceback.print_exc()
                self.send_error(500)

    with ThreadingHTTPServer(("127.0.0.1", 0), API) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cfg = dict(
            url="http://127.0.0.1:" + str(server.server_port),
            token=token,
            dir=str(dest),
            games=games,
            engine=engine,
            wide=variant == "wide",
        )
        script = (
            "const cfg=" + json.dumps(cfg) + ";\n" + (base / "browser.mjs").read_text()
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
    run(
        sys.argv[1],
        json.loads(sys.argv[2]),
        variant=sys.argv[3] if len(sys.argv) > 3 else "normal",
    )
