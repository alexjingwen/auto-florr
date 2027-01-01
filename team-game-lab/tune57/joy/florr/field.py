"""Florr field-only adapter. No browser, model or AutoPlay import at module load."""

from __future__ import annotations

import math
import os
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
from joy_pipeline import Action, Frame, JoyPipeline, Plan

WAIT = {"task": "wait"}
CLOCK = time.monotonic


def ms(t):
    return round((CLOCK() - t) * 1000, 2)


def observe(path, size, last):
    """Stop at the first unreadable frame, UI, missing health or non-game state."""
    import actor_priority
    import cv2
    import florr_actor
    import florr_growth
    import florr_status
    import team_live

    state = florr_status.classify(str(path))
    if state != "playing":
        return None, state
    image = cv2.imread(str(path))
    if image is None or list(image.shape[1::-1]) != size:
        return None, "size"
    aligned = florr_status.aligned(image)
    if florr_growth.panel(aligned).get("panel"):
        return None, "panel"
    risk = florr_actor.field_risk(image)
    hp = risk.get("hp")
    if hp is None or not 0 < hp <= 1:
        return None, "health_unknown"
    reasons = actor_priority.danger("florr", risk, last)
    return dict(
        image=image,
        risk=risk,
        reasons=reasons,
        xp=team_live.experience_width(aligned),
        sample=florr_actor.scene_sample(image),
    ), None


class LocalModels:
    def __init__(self, workers, directory):
        self.workers = workers
        self.directory = directory

    def plan(self, k, f):
        import trial50

        # AutoPlay field planner only calls local route38. Never give it an input sink.
        live = SimpleNamespace(guide={}, stats={k: {}})
        return trial50.decide_field(live, k, None, f["image"])

    def act(self, k, f, goal, idle):
        import actor_priority
        import combat50
        import cv2
        import florr_actor
        import team_runtime
        import team_vision

        if not self.workers[k].get("steering"):
            raise RuntimeError("missing native steering decoder")
        t = CLOCK()
        im = f["image"].copy()
        h, w = im.shape[:2]
        cursor = f["cursor"]
        if cursor:
            florr_actor.draw_cursor(im, cursor)
        view = self.directory / (k + ".pointer.png")
        if not cv2.imwrite(str(view), im, [cv2.IMWRITE_PNG_COMPRESSION, 1]):
            raise OSError("frame")
        prompt = goal.get("text", "")
        if f["reasons"]:
            prompt = actor_priority.local_goal(f["reasons"])["text"]
        prompt += "。你是画面中心角色，指针相对角色的方向控制移动。根据画面自主决定移动方向、攻击、防御或等待。"
        if idle:
            prompt += "上次行动未产生输入，请根据最新画面复核。"
        # Same symmetric camera-relative vocabulary as AutoPlay combat50. Neither the
        # planner nor the arbiter chooses a direction, target or button.
        opts = combat50.vectors(h)
        buttons = [None, "Shift", "RB"] if f["reasons"] else [None, "Space", "Shift", "LB"]
        if not cursor:
            buttons = [x for x in buttons if x not in ("LB", "RB")]
        # As in AutoPlay combat50, stop giving a repeated idle the same soft
        # bonus as useful movement. The native decoder can still emit idle.
        moving=opts
        if idle and os.getenv("AUTOPLAY_JOY_RECHECK")=="1":
            moving=[p for p in opts if any(p)]
            prompt+="若仍有通行空间，观察最新画面，试一种有实际进展的动作。"
        request = dict(moves=moving, buttons=buttons, uniform=True, retry=True, recheck=bool(idle))
        pre = ms(t)
        t = CLOCK()
        token = team_runtime._active.set(self.workers)
        try:
            result = team_runtime.infer(k, str(view), prompt, steering=request)
        finally:
            team_runtime._active.reset(token)
        diag = result.get("diagnostics") or {}
        metrics = {"pre_ms": pre, "worker_ms": ms(t)}
        for src in (diag, result):
            for key in ("seconds", "prefill_ms", "decode_ms", "vision_ms", "encode_ms", "queue_ms"):
                if type(src.get(key)) in (int, float) and math.isfinite(src[key]):
                    metrics[key] = round(src[key], 5)
        if team_vision.confirmed_idle(result):
            return None, "idle", metrics
        cmd = team_vision.packet(result.get("action"))
        if (
            result.get("parseError")
            or result.get("rejected")
            or not diag.get("selected")
            or not cmd
            or cmd.get("wheel")
            or [cmd["dx"], cmd["dy"]] not in opts
            or len(cmd["keys"]) != 6
            or any(key not in buttons for row in cmd["keys"] for key in row)
        ):
            return None, "invalid", metrics
        if cmd["dx"] or cmd["dy"]:
            # The camera origin is not sent to either model as a target. Unknown
            # pointer can move but cannot click or drag.
            origin = cursor or [w // 2, h // 2]
            end = [w // 2 + cmd["dx"], h // 2 + cmd["dy"]]
            cmd["dx"], cmd["dy"] = end[0] - origin[0], end[1] - origin[1]
        else:
            origin = cursor or [w // 2, h // 2]
            end = origin
        if origin == end and not any(cmd["keys"]):
            return None, "unchanged", metrics
        if not (0 <= end[0] < w and 0 <= end[1] < h):
            return None, "outside", metrics
        return dict(cmd=cmd, start=origin, end=end), "proposal", metrics


class Field:
    """One bounded latest-frame policy and one single-use input lease per role."""

    def __init__(self, task, k, mode, models, log, *, ttl=2.0, interval=6.0, changed=None):
        self.task, self.k, self.mode, self.models, self.log = task, k, mode, models, log
        self.ttl, self.interval = ttl, interval
        self.lock = threading.RLock()
        self.capture_lock = threading.Lock()
        self.closed = self.page = self.active = self.pending = self.latest = self.review = None
        self.seq = self.rev = self.stalls = 0
        self.cursor = None
        self.serial_due = 0
        self.idle = False
        self.changed = changed
        self.last_urgent = 0.0
        self.pipe = JoyPipeline(
            task,
            k,
            WAIT,
            plan=self.plan if mode == "joy" else None,
            decide=self.decide,
            apply=self.stage,
            release=self.release,
            frame_ttl=ttl,
            plan_interval=interval,
            plan_ttl=max(8.0, interval + 6.0),
        )

    def emit(self, event, **kw):
        self.log(event, role=self.k, mode=self.mode, **kw)

    def stop(self, why):
        with self.lock:
            if not self.closed:
                self.closed = why
                self.pending = None
                self.emit("stop", why=why)
                self.pipe.cancel()
            return dict(stop=self.closed)

    def plan(self, v):
        t = CLOCK()
        try:
            result = self.models.plan(self.k, v.frame.data)
            if result.get("task") != "play" or result.get("intent") not in (
                "travel",
                "escape",
                "fight",
            ):
                result = WAIT
            self.emit(
                "plan",
                seq=v.frame.seq,
                reason=v.reason,
                ms=ms(t),
                stale=v.cancelled(),
                intent=result.get("intent", "wait"),
            )
            return Plan(result, result.get("intent", "wait"))
        except Exception as e:
            self.emit("plan_error", kind=type(e).__name__, ms=ms(t))
            return Plan(WAIT, "wait")

    def decide(self, v):
        f = v.frame
        with self.lock:
            if self.pending or f.data["rev"] != self.rev or f.data["cursor"] != self.cursor:
                return
        if not f.urgent:
            if self.mode == "serial" and CLOCK() >= self.serial_due:
                planned = self.plan(v)
                with self.lock:
                    if (
                        not self.closed
                        and v.version == self.pipe.version
                        and not self.latest.urgent
                        and CLOCK() - f.at <= 8.0
                    ):
                        self.serial_due = CLOCK() + self.interval
                        self.pipe.set_goal(planned.goal, planned.phase)
                return
            if v.goal["task"] == "wait":
                return
        t = CLOCK()
        try:
            cmd, kind, metrics = self.models.act(self.k, f.data, v.goal, self.idle)
        except Exception as e:
            self.emit("model_error", kind=type(e).__name__, ms=ms(t))
            self.stop("worker_error")
            return
        self.emit(
            "decision",
            seq=f.seq,
            version=v.version,
            kind=kind,
            urgent=f.urgent,
            ms=ms(t),
            age_ms=ms(f.at),
            stale=v.cancelled(),
            **metrics,
        )
        if not v.cancelled():
            self.idle = kind == "idle"
            if cmd:
                return Action(cmd)

    def stage(self, v, a):
        with self.lock:
            if not self.valid(v):
                self.emit("discard", seq=v.frame.seq, reason="stage")
                return
            if self.pending:
                self.emit("discard", seq=self.pending[0].frame.seq, reason="newer")
            self.pending = (v, a.payload)

    def release(self, reason):
        with self.lock:
            self.emit("release", reason=reason)
            if reason not in ("wait", "idle"):
                self.pending = None
                if self.active:
                    self.active["revoked"] = True

    def valid(self, v, issued=False):
        f = v.frame
        fresh = self.latest
        return bool(
            not self.closed
            and fresh
            and not v.cancelled()
            and (f.task, f.role, f.life, f.screen, f.urgent, v.version)
            == (self.task, self.k, fresh.life, fresh.screen, fresh.urgent, self.pipe.version)
            and f.seq <= fresh.seq
            and self.rev == f.data["rev"] + int(issued)
            and (issued or self.cursor == f.data["cursor"])
            and 0 <= CLOCK() - fresh.at <= min(0.85, self.ttl)
        )

    def grant(self):
        # Called only by the browser's one frame loop and only on a fresh recheck.
        if self.active or not self.pending:
            return {}
        v, cmd = self.pending
        self.pending = None
        if not self.valid(v):
            self.emit("discard", seq=v.frame.seq, reason="grant")
            return {}
        self.rev += 1
        target = cmd["end"] if cmd["start"] != cmd["end"] else self.cursor
        self.active = dict(view=v, cmd=cmd, cursor=target, t=CLOCK(), revoked=False)
        self.emit(
            "issued",
            ticket=self.rev,
            seq=v.frame.seq,
            checked=self.latest.seq,
            version=v.version,
            age_ms=ms(v.frame.at),
        )
        return dict(ticket=self.rev, **cmd)

    def acknowledge(self, d):
        with self.lock:
            action = self.active
            if not action or d["ticket"] != self.rev:
                return self.stop("unexpected_receipt")
            self.active = None
            v = action["view"]
            ok = d["ok"] and d["count"] > 0 and d["cursor"] == action["cursor"]
            self.emit(
                "receipt",
                seq=v.frame.seq,
                ticket=self.rev,
                ok=ok,
                count=d["count"],
                native_ms=d["native_ms"],
                roundtrip_ms=ms(action["t"]),
                age_ms=ms(v.frame.at),
            )
            if not d["released"] or (not ok and not d.get("cancelled")):
                return self.stop("ambiguous_receipt")
            if ok and self.valid(v, issued=True):
                self.review = (v, CLOCK(), [])
            if d["cursor"] != self.cursor:
                self.pending = None
            self.cursor = d["cursor"]
            return {}

    def check(self, d):
        with self.lock:
            return dict(
                allow=bool(
                    self.active
                    and d["ticket"] == self.rev
                    and self.page == d["page"]
                    and not self.active["revoked"]
                    and self.valid(self.active["view"], issued=True)
                )
            )

    def verify(self, f):
        if not self.review:
            return
        v, after, post = self.review
        if f.at < after:
            return
        if f.urgent != v.frame.urgent or v.version != self.pipe.version:
            self.review = None
            return
        before = v.frame.data
        delta = f.data["xp"] - before["xp"]
        change = self.changed(before["sample"], f.data["sample"])
        # XP width is a visual proxy, not a kill or reward label. Require two
        # independent captures before changing a plan on an apparent gain.
        post.append((delta, change))
        if len(post) < 2:
            return
        self.review = None
        gain = all(2 <= dx <= 40 for dx, _ in post) and before["xp"] > 0
        self.stalls = self.stalls + 1 if all(d < 0.025 for _, d in post) and not gain else 0
        reason = "done" if gain else "blocked" if self.stalls >= 3 else "continue"
        self.emit("verify", source=v.frame.seq, seq=f.seq, delta=delta, scene=change, result=reason)
        if reason != "continue":
            self.stalls = 0
            self.serial_due = 0
            self.pipe.set_goal(WAIT)
            self.pipe.wake(reason)
            self.pending = None

    def ingest(self, d, data, at):
        with self.lock:
            if self.closed:
                return self.stop(self.closed)
            if self.page is None:
                self.page = d["page"]
            if d["page"] != self.page or d["seq"] <= self.seq:
                return self.stop("page_or_order")
            if not 0 <= CLOCK() - at <= min(0.85, self.ttl):
                return self.stop("stale_capture")
            self.seq = d["seq"]
            if data["reasons"]:
                self.last_urgent = CLOCK()
            elif self.latest and self.latest.urgent and CLOCK() - self.last_urgent < 0.6:
                data["reasons"] = self.latest.data["reasons"]
            # No input is issued between beginning a screenshot and this call.
            # A receipt may, however, finish during capture. Drop an obsolete cursor.
            if d["rev"] != self.rev:
                return self.stop("revision")
            stable = d["stable"] and (
                self.active is None or d["cursor"] == self.active["cursor"]
            )
            if self.active is None and d["cursor"] != self.cursor:
                stable = False
            if stable:
                self.cursor = d["cursor"]
            data.update(cursor=d["cursor"], rev=self.rev)
            f = Frame(
                self.task, self.k, self.seq, self.page, "playing", data, at, bool(data["reasons"])
            )
            scope_changed = self.latest and self.latest.urgent != f.urgent
            self.latest = f
            self.emit(
                "frame",
                seq=f.seq,
                urgent=f.urgent,
                hp=data["risk"]["hp"],
                xp=data["xp"],
                busy=bool(self.active),
                capturing_during_input=d.get("capturingDuringInput",False),
                stable=stable,
                observe_ms=data["observe_ms"],
                capture_ms=d["capture_ms"],
                age_ms=ms(at),
            )
            self.verify(f)
            if scope_changed:
                self.pending = None
                self.serial_due = 0
                if self.active:
                    self.active["revoked"] = True
            stats = self.pipe.stats()
            if stats["last_error"]:
                return self.stop("pipeline_error")
            if stable and not self.active and not self.review and self.pending:
                grant = self.grant()
                if grant:
                    return grant
            if not stable and scope_changed:
                self.pipe.set_goal(WAIT)
            serial_busy = self.mode == "serial" and (
                stats["busy"] or stats["queued"] or self.active
            )
            if stable and (not serial_busy or scope_changed):
                self.pipe.submit(f)
            return {}
