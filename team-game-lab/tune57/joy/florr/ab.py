"""One bounded local AutoPlay Florr trial. Defaults to a read-only field probe."""

from __future__ import annotations

import argparse
import contextlib
import json
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from field import CLOCK, Field, LocalModels, ms, observe

HERE = Path(__file__).resolve().parent


def summary(path):
    events = [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
    out = {}
    for k, mode in sorted(
        set(
            (e["role"], e.get("mode", "probe"))
            for e in events
            if "role" in e and e["event"] != "pipeline"
        )
    ):
        rows = [r for r in events if r.get("role") == k and r.get("mode", "probe") == mode]

        def group(event):
            return [r for r in rows if r["event"] == event]

        def dist(items, key):
            vals = sorted(r[key] for r in items if key in r)
            if not vals:
                return []
            result=[]
            for p in (.5,.95):
                position=(len(vals)-1)*p
                low=int(position)
                high=min(low+1,len(vals)-1)
                result.append(round(vals[low]+(vals[high]-vals[low])*(position-low),2))
            return result

        frames = group("frame")
        elapsed = frames[-1]["s"] - frames[0]["s"] if frames else 0
        sent = [r for r in group("receipt") if r["ok"]]
        dec = group("decision")
        plans = group("plan") + group("plan_error")

        def overlap(a, key, b, key2):
            return max(a["s"] - a[key] / 1000, b["s"] - b[key2] / 1000) < min(a["s"], b["s"])

        out[k + "-" + mode] = dict(
            seconds=round(elapsed, 2),
            frames=len(frames),
            menu_screens=[r["state"] for r in group("menu_screen")],
            menu_attempts=len(group("menu_decision")),
            menu_receipts=sum(r["ok"] for r in group("menu_receipt")),
            decisions=len(dec),
            outputs=Counter(d["kind"] for d in dec),
            stale=sum(d["stale"] for d in dec),
            issued=len(group("issued")),
            receipts=len(sent),
            failed=len(group("receipt")) - len(sent),
            receipts_per_minute=round(60 * len(sent) / elapsed, 2) if elapsed else None,
            frames_during_input=sum(f.get("capturing_during_input",bool(f["busy"])) for f in frames),
            decisions_during_input=sum(
                any(overlap(d, "ms", a, "native_ms") for a in sent) for d in dec
            ),
            decisions_during_plan=sum(any(overlap(d, "ms", a, "ms") for a in plans) for d in dec),
            plans=len(plans),
            plan_errors=len(group("plan_error")),
            review=Counter(r["result"] for r in group("verify")),
            xp_width=[frames[0]["xp"], frames[-1]["xp"]] if frames else [],
            hp_min=min((f["hp"] for f in frames), default=None),
            p50_p95_ms=dict(
                capture=dist(frames, "capture_ms"),
                observe=dist(frames, "observe_ms"),
                worker=dist(dec, "worker_ms"),
                pre=dist(dec, "pre_ms"),
                plan=dist(plans, "ms"),
                native=dist(sent, "native_ms"),
                to_issue=dist(group("issued"), "age_ms"),
                to_ack=dist(sent, "age_ms"),
            ),
            stop=[r["why"] for r in group("stop")],
        )
    return out


class Trial:
    def __init__(self, args, directory, workers):
        import florr_actor

        self.args = args
        self.paths = {k: directory / (k + ".png") for k in args.roles}
        self.base = CLOCK()
        self.start = None
        self.lock = threading.Lock()
        self.events = args.out / "events.jsonl"
        self.signal = threading.Event()
        self.key = "/" + secrets.token_urlsafe(32)
        self.models = LocalModels(workers, directory)
        self.phases = {"paired": ["serial", "joy"], "reverse": ["joy", "serial"]}.get(
            args.mode, [args.mode]
        )
        self.fields = {
            k: Field(
                self.key,
                k,
                self.phases[0],
                self.models,
                self.log,
                ttl=args.ttl,
                interval=args.interval,
                changed=florr_actor.scene_change,
            )
            for k in args.roles
        }
        self.menu = None
        if args.resume_b:
            from resume import Resume

            self.menu = Resume(self)

    def log(self, event, **kw):
        with self.lock:
            with self.events.open("a") as file:
                file.write(
                    json.dumps(
                        dict(s=round(CLOCK() - self.base, 5), event=event, **kw),
                        ensure_ascii=False,
                        allow_nan=False,
                    )
                    + "\n"
                )

    def stopping(self):
        return (
            self.signal.is_set()
            or (self.args.out / "STOP").exists()
            or (
                len(self.phases) == 1
                and self.start is not None
                and CLOCK() - self.start >= self.args.seconds
            )
        )

    def request(self, d):
        k = d["k"]
        f = self.fields[k]
        op = d["op"]
        if op == "ack":
            return self.menu.ack(d) if self.menu else f.acknowledge(d)
        if op == "stop":
            return f.stop(d["reason"])
        if self.stopping() or f.closed:
            return f.stop(f.closed or "limit_or_cancel")
        if op == "guard":
            if self.menu:
                return dict(allow=self.menu.valid(d["ticket"], d["page"]))
            return f.check(d)
        if op != "frame":
            return f.stop("protocol")
        with f.capture_lock:
            if self.menu:
                reply = self.menu.on_frame(self.paths[k], d)
                if reply is not None:
                    return reply
            at = CLOCK() - (time.time() - d["at"] / 1000)
            t = CLOCK()
            old = f.latest.data["risk"] if f.latest else None
            info, blocked = observe(self.paths[k], d["size"], old)
            if blocked:
                return f.stop(blocked)
            info["observe_ms"] = ms(t)
            if not self.args.live:
                self.log(
                    "probe",
                    role=k,
                    mode=f.mode,
                    hp=info["risk"]["hp"],
                    xp=info["xp"],
                    capture_ms=d["capture_ms"],
                    observe_ms=info["observe_ms"],
                )
                return f.stop("ready")
            if self.start is None:
                self.start = CLOCK()
            if self.stopping():
                return f.stop("limit_or_cancel")
            if len(self.phases) > 1 and CLOCK() - self.start >= self.args.seconds:
                if f.active:
                    with f.lock:
                        if f.active:
                            f.active["revoked"] = True
                    return {}
                f.stop("segment_end")
                clean = f.pipe.close(timeout=5.0)
                self.log("pipeline", role=k, mode=f.mode, clean=clean, stats=f.pipe.stats())
                if not clean:
                    return f.stop("drain_failed")
                self.phases.pop(0)
                next_field = Field(
                    self.key,
                    k,
                    self.phases[0],
                    self.models,
                    self.log,
                    ttl=self.args.ttl,
                    interval=self.args.interval,
                    changed=f.changed,
                )
                next_field.seq, next_field.rev = f.seq, f.rev
                next_field.cursor, next_field.page = f.cursor, f.page
                self.fields[k] = next_field
                self.start = CLOCK()
                self.log("switch", role=k, mode=next_field.mode)
                return dict(mode=next_field.mode)
            return f.ingest(d, info, at)

    def serve(self):
        trial = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                if not secrets.compare_digest(self.path, trial.key) or self.headers.get("Origin"):
                    self.send_error(404)
                    return
                try:
                    n = int(self.headers.get("Content-Length", 0))
                    if not 0 < n < 4096:
                        raise ValueError("bad request")
                    result = trial.request(json.loads(self.rfile.read(n)))
                    data = json.dumps(result).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except Exception as exc:
                    trial.log("bridge_error", kind=type(exc).__name__)
                    trial.signal.set()
                    self.send_error(500)

        return ThreadingHTTPServer(("127.0.0.1", 0), Handler)

    def run(self):
        import ego_driver
        import team_ego
        import team_runtime

        self.log(
            "begin",
            mode=self.args.mode,
            live=self.args.live,
            period=self.args.period,
            ttl=self.args.ttl,
            seconds=self.args.seconds,
            interval=self.args.interval,
        )
        with self.serve() as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            config = dict(
                roster=list(self.fields),
                mode=self.phases[0],
                period=self.args.period,
                endpoint="http://127.0.0.1:" + str(server.server_port) + self.key,
                paths={k: str(path) for k, path in self.paths.items()},
                engine=(ego_driver.ASSETS / "adaptive.mjs").as_uri(),
            )
            source = (
                "const data="
                + json.dumps(config)
                + ";\n"
                + team_ego.PREPARE
                + (HERE / "field.mjs").read_text()
            )
            try:
                # The Ego child has its own process group. Ctrl-C requests a clean
                # stop via the bridge; never terminate a process holding down keys.
                with subprocess.Popen(
                    [ego_driver.EGO, "nodejs"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    start_new_session=True,
                ) as proc:
                    attempt = source
                    checked = CLOCK()
                    while True:
                        try:
                            output, _ = proc.communicate(attempt, timeout=0.25)
                            break
                        except subprocess.TimeoutExpired:
                            attempt = None
                        if self.args.live and CLOCK() - checked > 3 and not self.stopping():
                            checked = CLOCK()
                            try:
                                team_runtime.check_memory()
                            except Exception as exc:
                                self.log("memory_stop", kind=type(exc).__name__)
                                self.signal.set()
                        if self.stopping():
                            for f in self.fields.values():
                                f.stop("limit_or_cancel")
                    status = next(
                        (x for x in output.splitlines() if x.startswith("FIELD_RESULT ")), None
                    )
                    if proc.returncode or not status:
                        issue = next(
                            (
                                x.split()[0]
                                for x in output.splitlines()
                                if x.startswith(("MISSING_ROLE ", "FLORR_BUSY "))
                            ),
                            "browser_exit",
                        )
                        self.log("browser_failure", why=issue, code=proc.returncode)
                        for f in self.fields.values():
                            f.stop(issue)
                        raise RuntimeError(issue)
            finally:
                server.shutdown()
                thread.join(2)
                if self.menu:
                    self.menu.close()
                for f in self.fields.values():
                    f.stop("session_end")
                    clean = f.pipe.close(timeout=5)
                    self.log("pipeline", role=f.k, clean=clean, stats=f.pipe.stats())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--app", type=Path, default=Path.home() / ".dsh/team-game/app")
    p.add_argument("--out", type=Path)
    p.add_argument("--summary", type=Path, help="read an existing trial directory and exit")
    p.add_argument("--mode", choices=("serial", "joy", "paired", "reverse"), default="serial")
    p.add_argument("--roles", choices=("A", "B", "AB"), default="A")
    p.add_argument(
        "--resume-b",
        action="store_true",
        help="allow an idle notice and guest entry before a Duo B paired trial",
    )
    p.add_argument("--live", action="store_true", help="allow verified in-field model actions")
    p.add_argument("--seconds", type=int, default=60)
    p.add_argument("--period", type=int, default=175, help="minimum frame spacing in milliseconds")
    p.add_argument("--interval", type=float, default=6)
    p.add_argument("--ttl", type=float, default=3)
    a = p.parse_args()
    if a.summary:
        print(json.dumps(summary(a.summary / "events.jsonl"), ensure_ascii=False, indent=2))
        return
    if not (
        1 <= a.seconds <= 1800
        and 80 <= a.period <= 500
        and 1 <= a.interval <= 120
        and 0.25 <= a.ttl <= 3
    ):
        p.error("invalid time bounds")
    if a.mode in ("paired", "reverse") and (len(a.roles) != 1 or not a.live):
        p.error("paired modes require --live and one role")
    if a.resume_b and (a.roles != "B" or a.mode not in ("paired", "reverse") or not a.live):
        p.error("--resume-b requires --live --roles B and paired or reverse")
    if not a.out:
        p.error("--out requires a new private trial directory")
    a.out = a.out.resolve()
    a.out.mkdir(mode=0o700, parents=True, exist_ok=False)
    print("STOP", a.out / "STOP", flush=True)
    sys.path.insert(0, str(a.app.resolve()))
    import cv2
    import team_live

    cv2.setNumThreads(1)
    if a.live:
        # AutoPlay trial50.decide_field only uses local route38. Check the
        # listener before reserving any model memory. No remote fallback.
        with socket.create_connection(("127.0.0.1", 11439), timeout=2):
            pass
    context = (
        team_live.florr_workers(tuple(a.roles), low_memory=True)
        if a.live
        else contextlib.nullcontext({})
    )
    stop = threading.Event()
    for signal_no in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signal_no, lambda *_: stop.set())
    with tempfile.TemporaryDirectory(dir=a.out) as path, context as workers:
        trial = Trial(a, Path(path), workers)
        trial.signal = stop
        if not trial.stopping():
            try:
                trial.run()
            finally:
                print(json.dumps(summary(trial.events), indent=2, ensure_ascii=False))
        if not a.live and any(f.closed != "ready" for f in trial.fields.values()):
            raise SystemExit(2)
        if a.live and any(f.closed != "limit_or_cancel" for f in trial.fields.values()):
            raise SystemExit(3)


if __name__ == "__main__":
    main()
