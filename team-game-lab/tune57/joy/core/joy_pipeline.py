"""One bounded slow planner and one serial action path per task/role.

Callbacks are synchronous. Frames, plans and payloads must be immutable snapshots.
See joy_pipeline.md for the lifecycle, cancellation and threading contract.
"""
from __future__ import annotations

from collections import Counter
from contextvars import copy_context
from dataclasses import dataclass, field
import math
import threading
import time
from typing import Any, Callable


@dataclass(frozen=True)
class Frame:
    task: str
    role: str
    seq: int
    life: int | str
    screen: str
    data: Any
    at: float = field(default_factory=time.monotonic)
    urgent: bool = False
    version: int | None = None


@dataclass(frozen=True)
class Plan:
    goal: Any
    phase: str = ""


@dataclass(frozen=True)
class Action:
    payload: Any
    verify: bool = False


@dataclass(frozen=True)
class View:
    frame: Frame
    goal: Any
    phase: str
    version: int
    reason: str
    cancelled: Callable[[], bool]


def _number(value):
    return type(value) in (float, int) and math.isfinite(value)


class JoyPipeline:
    """Use submit for async actions, or tick for caller-thread actions, never both."""

    def __init__(self, task, role, goal, *, plan, decide, apply, release, verify=None,
                 frame_ttl=1.5, plan_ttl=30., plan_interval=10., verify_timeout=5.,
                 clock=time.monotonic):
        if not task or not role or goal is None:
            raise ValueError("task, role and initial goal required")
        if not all(callable(fn) for fn in (decide, apply, release, clock)):
            raise TypeError("expected synchronous callbacks")
        if any(fn is not None and not callable(fn) for fn in (plan, verify)):
            raise TypeError("expected synchronous callbacks")
        if not all(_number(t) and t > 0 for t in
                   (frame_ttl, plan_ttl, plan_interval, verify_timeout)):
            raise ValueError("deadlines must be finite and positive")
        self.task, self.role = task, role
        self._plan, self._decide, self._apply = plan, decide, apply
        self._release, self._verify = release, verify
        self._clock = clock
        self._frame_ttl, self._plan_ttl = frame_ttl, plan_ttl
        self._interval, self._verify_timeout = plan_interval, verify_timeout
        self._cv = threading.Condition()
        self._goal, self._phase = goal, ""
        self._standing = Plan(goal)
        self._expires = math.inf
        self._version = self._epoch = self._request = 0
        self._latest = self._context = self._review = self._candidate = None
        self._seq, self._at, self._scope = -1, -math.inf, None
        self._reason, self._due = "start", -math.inf
        self._planned_seq = -1
        self._mode = self._slow = self._fast = self._owner = None
        self._pending = self._planning = self._paused = self._closed = False
        self._release_reason = self._held = None
        self._release_failed = False
        self._home = copy_context()
        self._counts = Counter()
        self._last_error = ""

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_):
        if not self.close() and exc_type is None:
            raise RuntimeError("JoyPipeline shutdown incomplete")

    @property
    def version(self):
        with self._cv:
            return self._version

    def stats(self):
        with self._cv:
            return dict(self._counts, version=self._version, seq=self._seq,
                        queued=int(self._pending), busy=self._owner is not None,
                        planning=self._planning, ready=self._candidate is not None,
                        verifying=self._review is not None, closed=self._closed,
                        paused=self._paused, release_failed=self._release_failed,
                        last_error=self._last_error)

    def _error(self, source, error):
        self._counts["errors"] += 1
        self._last_error = source + "/" + type(error).__name__

    def _wake(self, reason):
        self._request += 1
        self._reason = reason
        self._candidate = None
        self._cv.notify_all()

    def wake(self, reason="requested"):
        """Supersede outstanding planner work without invalidating the actor."""
        with self._cv:
            if self._closed or self._paused or not self._plan:
                return False
            self._wake(reason or "requested")
            return True

    def _reset(self, reason):
        self._epoch += 1
        self._latest = self._context = self._review = None
        self._pending = False
        self._release_reason = reason
        self._wake(reason)

    def _restore(self):
        if self._expires != math.inf:
            self._goal, self._phase = self._standing.goal, self._standing.phase
            self._expires = math.inf
            self._version += 1
            self._counts["restored"] += 1

    def set_goal(self, goal, phase=""):
        if goal is None:
            raise ValueError("goal required")
        with self._cv:
            if self._closed:
                raise RuntimeError("pipeline closed")
            self._reset("goal")
            self._goal, self._phase = goal, phase
            self._standing = Plan(goal, phase)
            self._expires = math.inf
            self._version += 1
            self._paused = False
            version = self._version
        self._flush_sync()
        return version

    def cancel(self):
        """Pause until set_goal. In-flight callbacks observe cancellation."""
        with self._cv:
            if self._closed or self._paused:
                return False
            self._paused = True
            self._reset("cancel")
        self._flush_sync()
        return True

    def _valid(self, f, now):
        return (not self._paused and not self._closed and isinstance(f, Frame)
                and f.task == self.task and f.role == self.role
                and type(f.seq) is int and f.seq > self._seq
                and type(f.urgent) is bool and isinstance(f.screen, str) and f.screen
                and ((isinstance(f.life, str) and f.life) or
                     (type(f.life) is int and f.life >= 0 and
                      not (self._scope and type(self._scope[0]) is int
                           and f.life < self._scope[0])))
                and _number(f.at) and f.at >= self._at and 0 <= now - f.at <= self._frame_ttl
                and (f.version is None or
                     (type(f.version) is int and f.version == self._version)))

    def submit(self, frame):
        """Nonblocking latest-only mailbox. True denotes admission, not execution."""
        return self._offer(frame, "async")

    def tick(self, frame):
        """Run fast callbacks synchronously in the caller's thread, planner in background."""
        return self._offer(frame, "sync")

    def _offer(self, frame, mode):
        with self._cv:
            if self._mode and self._mode != mode:
                raise RuntimeError("cannot mix submit and tick")
            now = self._clock()
            if (not self._valid(frame, now)
                    or (mode == "sync" and self._owner is not None)):
                self._counts["rejected"] += 1
                return False
            scope = (frame.life, frame.screen, frame.urgent)
            if self._scope and self._scope != scope:
                self._reset("urgent" if frame.urgent else "scope")
                self._restore()
            self._scope = scope
            self._seq, self._at = frame.seq, frame.at
            self._latest, self._context = frame, copy_context()
            if self._pending:
                self._counts["overwritten"] += 1
            self._pending = True
            self._counts["accepted"] += 1
            if self._mode is None:
                self._mode = mode
                if self._plan is not None:
                    self._slow = self._start(self._planner, "plan")
                if mode == "async":
                    self._fast = self._start(self._actor, "act")
            if mode == "sync":
                self._owner = threading.get_ident()
            self._cv.notify_all()
        if mode == "sync":
            self._drain()
        return True

    def _start(self, target, name):
        thread = threading.Thread(target=target, name=f"joy-{self.role}-{name}", daemon=True)
        thread.start()
        return thread

    def _view(self, reason, planning=False):
        frame = self._latest
        version, epoch, request = self._version, self._epoch, self._request
        limit = self._plan_ttl if planning else self._frame_ttl
        # A committed input can still be checked after its planning phase expires.
        expires = math.inf if planning or reason == "verify" else self._expires

        def cancelled():
            with self._cv:
                now = self._clock()
                return (epoch != self._epoch or version != self._version
                        or (planning and request != self._request)
                        or now > expires or not 0 <= now - frame.at <= limit)

        return View(frame, self._goal, self._phase, version, reason, cancelled)

    def _can_plan(self):
        f = self._latest
        if not f or f.urgent or self._candidate is not None or self._review is not None:
            return False
        now = self._clock()
        return (0 <= now - f.at <= self._frame_ttl
                and (bool(self._reason) or
                     (f.seq > self._planned_seq and now >= self._due)))

    def _planner(self):
        while True:
            with self._cv:
                self._cv.wait_for(lambda: self._closed or self._can_plan())
                if self._closed:
                    return
                view = self._view(self._reason or "interval", planning=True)
                self._planned_seq = view.frame.seq
                context = self._context.copy()
                self._reason, self._planning = "", True
                self._counts["plans"] += 1
            try:
                result = context.run(self._plan, view)
                if result is not None and (not isinstance(result, Plan) or result.goal is None):
                    raise TypeError("plan must return Plan or None")
            except Exception as exc:
                with self._cv:
                    self._error("plan", exc)
                result = None
            with self._cv:
                self._planning = False
                self._due = self._clock() + self._interval
                if view.cancelled():
                    self._counts["stale_plans"] += 1
                    if not self._reason and self._seq > view.frame.seq:
                        self._wake("expired")
                elif result is not None:
                    self._candidate = (view, result)
                self._cv.notify_all()
            del context, view, result

    def _adopt(self):
        # Called only by the actor, between callbacks, never during verification.
        view, result = self._candidate
        self._candidate = None
        if view.cancelled():
            self._counts["stale_plans"] += 1
            self._wake("expired")
            return
        self._goal, self._phase = result.goal, result.phase
        self._expires = view.frame.at + self._plan_ttl
        self._version += 1
        self._counts["adopted"] += 1
        if self._held is not None:
            self._release_reason = "plan"
        self._cv.notify_all()

    def _actor(self):
        while True:
            with self._cv:
                while not self._pending and not self._release_reason:
                    if self._closed:
                        return
                    delay = None
                    if self._held is not None:
                        delay = min(self._at + self._frame_ttl, self._expires) - self._clock()
                        if delay <= 0:
                            self._release_reason = "idle"
                            break
                    self._cv.wait(delay)
                self._owner = threading.get_ident()
            self._drain()

    def _flush_sync(self):
        with self._cv:
            if self._mode == "async" or self._owner is not None or not self._release_reason:
                return
            self._owner = threading.get_ident()
        self._drain()

    def _drain(self):
        try:
            self._run_owned()
        except BaseException:
            # E.g. Ctrl+C in a synchronous backend. Never strand the owner or keys.
            with self._cv:
                self._closed = True
                self._reset("interrupt")
                self._release_reason = None
                context = (self._held if self._held is not None else self._home).copy()
                self._held = None
            try:
                context.run(self._release, "interrupt")
            except BaseException as exc:
                with self._cv:
                    self._error("release", exc)
                    self._release_failed = True
            finally:
                with self._cv:
                    self._owner = None
                    self._cv.notify_all()
            raise

    def _run_owned(self):
        while True:
            with self._cv:
                if self._release_reason:
                    reason = self._release_reason
                    self._release_reason = None
                    context = (self._held if self._held is not None else self._home).copy()
                    self._held = None
                elif self._pending:
                    if self._candidate is not None and self._review is None:
                        self._adopt()
                        continue
                    if self._review is None and self._clock() > self._expires:
                        self._restore()
                        self._wake("expired")
                        if self._held is not None:
                            self._release_reason = "expired"
                        continue
                    self._pending = False
                    view = self._view("verify" if self._review else
                                      ("urgent" if self._latest.urgent else "act"))
                    if (view.cancelled() or
                            view.frame.version not in (None, view.version)):
                        self._counts["stale_actions"] += 1
                        if self._held is not None:
                            self._release_reason = "stale"
                        continue
                    reason = None
                    context = self._context.copy()
                    review = self._review
                else:
                    self._owner = None
                    self._cv.notify_all()
                    return
            if reason:
                try:
                    context.run(self._release, reason)
                except Exception as exc:
                    with self._cv:
                        self._error("release", exc)
                        self._paused = self._release_failed = True
                        self._reset("release_failed")
                        self._release_reason = None
                else:
                    with self._cv:
                        self._release_failed = False
                        self._counts["released"] += 1
                continue
            try:
                if review is None:
                    self._act(view, context)
                else:
                    self._check(view, context, review)
            except Exception as exc:
                with self._cv:
                    self._error(view.reason, exc)
                    if not view.cancelled():
                        self._finish("blocked")
                    elif self._held is not None:
                        self._release_reason = self._release_reason or "stale"
            finally:
                del view, context, review

    def _act(self, view, context):
        with self._cv:
            self._counts["decisions"] += 1
        action = context.run(self._decide, view)
        with self._cv:
            if view.cancelled():
                self._counts["stale_actions"] += 1
                if self._held is not None:
                    self._release_reason = self._release_reason or "stale"
                return
            if action is None:
                self._counts["waited"] += 1
                if self._held is not None:
                    self._release_reason = "wait"
                return
            if not isinstance(action, Action) or (action.verify and not self._verify):
                raise TypeError("Action or verifier missing")
            # Mark as potentially held before backend entry, even on a partial failure.
            self._held = context.copy()
            epoch = self._epoch
            self._counts["attempted"] += 1
        receipt = context.run(self._apply, view, action)
        with self._cv:
            self._counts["applied"] += 1
            if epoch == self._epoch and action.verify:
                # A frame captured while the input was in flight is not evidence.
                # Even a slow backend may have committed; do not retry on TTL alone.
                self._review = (action, receipt, self._seq, self._clock())
                self._release_reason = "verify"
            elif view.cancelled():
                self._release_reason = self._release_reason or "stale"

    def _finish(self, result):
        self._counts[result] += 1
        self._review = None
        if self._held is not None:
            self._release_reason = result
        if result in ("done", "blocked"):
            self._restore()
            self._wake(result)
        else:
            self._cv.notify_all()

    def _check(self, view, context, review):
        action, receipt, seq, after = review
        if view.frame.seq <= seq or view.frame.at < after:
            with self._cv:
                self._counts["pre_receipt"] += 1
            return
        if self._clock() - after >= self._verify_timeout:
            result = "blocked"
        else:
            result = context.run(self._verify, view, action, receipt)
        with self._cv:
            if view.cancelled():
                self._counts["stale_actions"] += 1
                return
            if result == "wait":
                self._counts["verify_wait"] += 1
            elif result in ("done", "blocked", "continue"):
                self._finish(result)
            else:
                raise ValueError("unknown verification result")

    def close(self, timeout=2.):
        """Request cancellation and release, then join with one shared deadline."""
        if not _number(timeout) or timeout < 0:
            raise ValueError("invalid timeout")
        until = time.monotonic() + timeout
        with self._cv:
            if not self._closed:
                self._closed = True
                self._reset("close")
            if self._owner == threading.get_ident() or threading.current_thread() is self._slow:
                return False
        self._flush_sync()
        for thread in (self._fast, self._slow):
            if thread is not None:
                thread.join(max(0., until - time.monotonic()))
        with self._cv:
            self._cv.wait_for(lambda: self._owner is None, max(0., until - time.monotonic()))
            return (self._owner is None and not self._release_failed
                    and self._release_reason is None and
                    not any(t and t.is_alive() for t in (self._fast, self._slow)))
