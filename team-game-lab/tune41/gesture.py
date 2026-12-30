import os, sys, time, json, secrets, threading, subprocess, contextvars, collections
from pathlib import Path
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import queue

HERE = Path(__file__).resolve().parent
root = Path(os.environ.get("DIR", HERE.parent)).resolve()
sys.path.insert(0, str(root))
import team_runtime, team_live, florr_actor, florr_status, compact_act_server as C

path = Path.cwd()
rows = json.loads(Path("cases.json").read_text())
sources = list(range(len(rows)))
for i, (state, box) in enumerate(rows.copy()):
    if box:
        sources.append(i)
        rows.append(("mismatch", None))
if (path / "gesture.jsonl").exists():
    raise FileExistsError("Archive gesture.jsonl before rerunning")
token = "/" + secrets.token_hex(18)
trials = []
commands = queue.Queue()
responses = queue.Queue()
done = queue.Queue()


def wrapper(r):
    try:
        ctx.copy().run(infer, r)
    except Exception:
        import traceback

        traceback.print_exc()
        commands.put(dict(cmd=None))
        done.put(False)
    else:
        done.put(True)


def infer(r):
    team_runtime.check_memory()
    frame = {"A": str(path / "frame.png")}
    states = {"A": florr_status.classify(frame["A"])}
    assert "afk" not in states.values()
    live.pointers["A"] = r["start"]
    raw = {}

    def move(a, s):
        raw.update(a)
        commands.put(dict(cmd=raw["A"]))
        return responses.get(timeout=12)

    t = time.monotonic()
    if rows[r["i"]][1] is not None:
        plan = team_live.quick_menu(frame, states)
    else:
        # Negative trial: ask for a missing label. Never interpret a quiet planner as model abstention.
        task, text = (
            ("ack", "确定")
            if rows[r["i"]][0] != "mismatch" or rows[sources[r["i"]]][0] == "lobby"
            else ("enter", "开始")
        )
        plan = dict(
            strategy="solo", brief="缺失目标", roles=dict(A=dict(task=task, text=text))
        )
    q = time.monotonic()
    if plan:
        report = florr_actor.turn(live, frame, plan, lambda: frame, move)
    else:
        report = {}
    duration = time.monotonic() - q
    trial = dict(
        i=r["i"],
        state=states["A"],
        planned=bool(plan),
        q=q - t,
        act=duration,
        load=C.gateway_load(),
        feedback=report.get("menuFeedback"),
        result=report.get("inputs"),
        cmd=raw.get("A"),
    )
    trials.append(trial)
    if not raw:
        commands.put(dict(cmd=None))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, body, mime="application/json"):
        self.send_response(200)
        self.send_header("Content-type", mime)
        self.send_header("Content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if (
            not self.path.startswith(token + "/")
            or not self.path.split("/")[-1].isdigit()
        ):
            return self.send_error(404)
        i = int(self.path.split("/")[-1])
        if not 0 <= i < len(rows):
            return self.send_error(404)
        import base64

        data = base64.b64encode(
            (path / "frames" / f"{sources[i]}.png").read_bytes()
        ).decode()
        self.reply(
            (
                "<body style='margin:0;display:grid;place-items:center;overflow:hidden;height:100vh;background:#111'><img draggable=false src='data:image/png;base64,"
                + data
                + "'><script>window.receipts=[];addEventListener('click',e=>{let b=document.images[0].getBoundingClientRect();receipts.push([e.clientX-b.left,e.clientY-b.top,e.isTrusted]);})</script>"
            ).encode(),
            "text/html",
        )

    def do_POST(self):
        if self.path != token:
            return self.send_error(403)
        try:
            r = json.loads(self.rfile.read(int(self.headers["content-length"])))
            if r["op"] == "infer":
                threading.Thread(target=wrapper, args=(r,), daemon=True).start()
                data = commands.get(timeout=35)
            else:
                if r["sent"]:
                    responses.put({"A": dict(sent=bool(r["events"]), cursor=r["end"])})
                assert done.get(timeout=12)
                t = trials[-1]
                assert r["i"] == t["i"]
                state, box = rows[r["i"]]
                events = r["events"]
                if box:
                    _, x, y, w, h = box
                    good = (
                        len(events) == 1
                        and events[0][2]
                        and x <= events[0][0] < x + w
                        and y <= events[0][1] < y + h
                    )
                else:
                    good = (
                        not events
                        and t["cmd"] is None
                        and t["result"] == {"A": "模型未选择动作"}
                    )
                t.update(events=events, good=good, expected=state)
                with open("gesture.jsonl", "a") as f:
                    print(json.dumps(t, ensure_ascii=False), file=f)
                if not good:
                    print("miss", t, flush=True)
                data = {}
            self.reply(json.dumps(data).encode())
        except Exception:
            import traceback

            traceback.print_exc()
            self.send_error(500)


with (
    ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server,
    team_live.florr_workers("A", True),
    patch("florr_actor.log"),
    patch("florr_actor.review_sample"),
):
    live = team_live.Live(None, None, None, "A")
    ctx = contextvars.copy_context()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    cfg = dict(
        engine=(root / "ego/adaptive.mjs").as_uri(),
        dir=str(path),
        url="http://127.0.0.1:" + str(server.server_port) + token,
        n=len(rows),
    )
    subprocess.run(
        [Path.home() / ".local/bin/ego-browser", "nodejs"],
        input="const cfg="
        + json.dumps(cfg)
        + ";\n"
        + (HERE / "gesture.mjs").read_text(),
        text=True,
        check=True,
    )
    server.shutdown()
print(collections.Counter((t["expected"], t["good"]) for t in trials))
