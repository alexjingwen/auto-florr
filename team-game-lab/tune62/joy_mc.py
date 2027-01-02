"""Minecraft adapter. Planning and inference are read-only. team_mc owns all input."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import time
import joytwin as jt
import joy_trace as trace
import field_vision
import actor_priority


def scene(s):
    return s.get("life"), s.get("activeWindow"), s.get("gameMode"), s.get("worldName")


def equipment(s):
    return s.get("inventory"), s.get("selected"), s.get("gear")


def unsafe(before, after):
    return (
        scene(before) != scene(after)
        or (after.get("health") or 0) <= 0
        or actor_priority.losing_air(
            after.get("safety") or {}, before.get("safety") or {}
        )
        or (after.get("health") or 0) < (before.get("health") or 0)
        or any(
            (after.get("safety") or {}).get(k)
            and (after.get("safety") or {}).get(k)
            != (before.get("safety") or {}).get(k)
            for k in ("enemy", "wet", "escaping")
        )
    )


def shifted(a, b):
    p = a.get("pos") or {}
    q = b.get("pos") or {}
    return any(abs(p.get(k, 0) - q.get(k, 0)) > 0.05 for k in "xyz") or any(
        abs((a.get(k) or 0) - (b.get(k) or 0)) > 0.02 for k in ("yaw", "pitch")
    )


class Engine:
    def __init__(self, slots, folder):
        self.lanes = {k: jt.Lane(k) for k in slots}
        self.folder = Path(folder)
        self.fast = ThreadPoolExecutor(
            max_workers=len(slots), thread_name_prefix="next-view"
        )
        self.slow = ThreadPoolExecutor(max_workers=1, thread_name_prefix="planner")
        self.scenes = jt.Latest(field_vision.service)
        self.future = None
        self.planning = None
        self.next = {}
        self.retired = {}
        self.serial = 0
        self.hints = {}

    def observe(self, k, view):
        path = view.get("path")
        if not path:
            return
        s = view["state"]
        trace.frame("observation", k, path, state=s)
        if not s.get("activeWindow") and (s.get("health") or 0) > 0:
            self.scenes.offer(k, scene(s), Path(path).read_bytes())

    def evidence(self, k, view, wait=0.0):
        data = self.scenes.evidence(
            k, scene(view["state"]), Path(view["path"]).read_bytes(), wait=wait
        )
        return {
            **({"画面": data} if data else {}),
            **({"实效": self.hints[k]} if self.hints.get(k) else {}),
        }

    def transition(self, reason):
        self.serial += 1
        if reason in ("emergency", "terminal"):
            self.hints.clear()
            with self.scenes.lock:
                self.scenes.mask_history.clear()
                self.scenes.waiting.clear()
                self.scenes.current.clear()
                self.scenes.cache.clear()
                self.scenes.changed.notify_all()
        for k, lane in self.lanes.items():
            lane.switch(reason)
            self.discard(k, reason)
        if self.planning:
            self.planning["discard"] = reason

    def discard(self, k, reason):
        old = self.next.pop(k, None)
        if old:
            cancelled = old[2].cancel()
            trace.event("preview.discard", slot=k, reason=reason, cancelled=cancelled)
            # Never enqueue repeated speculative work behind an outstanding request.
            if not cancelled:
                self.retired[k] = old[2]

    def ahead(self, k, initial, role, previous, predict):
        if k in self.next or (k in self.retired and not self.retired[k].done()):
            return None
        path = self.folder / (k + "-ahead.png")
        generation = self.serial

        def ready(msg):
            if (
                msg.get("path") != str(path)
                or not msg.get("state")
                or not path.is_file()
            ):
                trace.event(
                    "preview.invalid", slot=k, reason=msg.get("error", "missing")
                )
                return
            s = msg["state"]
            trace.frame(
                "preview",
                k,
                path,
                state=s,
                capture_ms=msg["captureMs"],
                offset_ms=msg["offsetMs"],
            )
            if (
                generation != self.serial
                or unsafe(initial, s)
                or equipment(initial) != equipment(s)
                or s.get("activeWindow")
                or k in self.next
            ):
                trace.event("preview.discard", slot=k, reason="scene")
                return
            view = dict(mode="offscreen", state=s, path=str(path))
            ticket = self.lanes[k].issue(scene(s))

            def actor():
                trace.event("preview.begin", slot=k, seq=ticket.seq)
                result = predict(k, view, role, previous)
                trace.event(
                    "preview.end", slot=k, seq=ticket.seq, action=result.get("action")
                )
                return result

            self.next[k] = (ticket, view, jt.submit(self.fast, actor))

        return path, ready

    def prediction(self, k, view, role, history, predict):
        saved = self.next.pop(k, None)
        if saved:
            ticket, snapshot, future = saved
            try:
                item = future.result()
            except Exception as exc:
                trace.event("preview.error", slot=k, error=type(exc).__name__)
                raise
            old = snapshot["state"]
            if (
                not unsafe(old, view["state"])
                and equipment(old) == equipment(view["state"])
                and self.lanes[k].goal == ticket.goal
                and time.monotonic() - ticket.at < 1.5
            ):
                return ticket, snapshot, item
            trace.event("preview.discard", slot=k, reason="stale")
        ticket = self.lanes[k].issue(scene(view["state"]))
        return ticket, view, predict(k, view, role, history)

    def feedback(self, k, before, after, packet, frame, waiting=False):
        if unsafe(before, after):
            self.hints.pop(k, None)
            self.lanes[k].switch("scene")
            return True
        effect = shifted(before, after) or equipment(before) != equipment(after)
        hint = self.lanes[k].observe(frame, packet, effect=effect, waiting=waiting)
        if hint:
            self.hints[k] = hint + "。结合最近回执复核目标条件。"
            return True
        if effect:
            self.hints.pop(k, None)
        return False

    def start_plan(self, views, mission, fn, *args):
        if self.future is not None:
            return
        tape = trace.current()
        if tape and any(t.is_alive() for t in tape.background):
            trace.event("planning.skipped", reason="previous planner still draining")
            return
        base = deepcopy(views)
        for k, v in base.items():
            copy = self.folder / (k + "-strategy.png")
            copy.write_bytes(Path(v["path"]).read_bytes())
            v["path"] = str(copy)
            trace.frame("plan.observation", k, copy, state=v["state"])
        self.planning = dict(
            start=time.monotonic(), mission=mission, base=base, version=self.serial
        )
        trace.event("planning.start", goal=self.serial)

        def work(*copied):
            result = fn(base, *copied)
            trace.event("planning.result", roles=result)
            return result

        self.future = jt.submit(self.slow, work, *deepcopy(args))

    def collect(self, views, mission, interrupt):
        if self.future is None:
            return None
        while not self.future.done():
            from concurrent.futures import wait

            wait((self.future,), timeout=0.12)
            local = interrupt()
            if local:
                self.transition("emergency")
                return local
        p = self.planning
        fut, self.future, self.planning = self.future, None, None
        reason = p.get("discard")
        try:
            result = fut.result()
        except Exception as exc:
            trace.event("planning.discard", reason=type(exc).__name__)
            return None
        if not reason:
            if mission != p["mission"] or p["version"] != self.serial:
                reason = "version"
            elif time.monotonic() - p["start"] > 30:
                reason = "expired"
            else:
                for k, v in views.items():
                    old, new = p["base"][k]["state"], v["state"]
                    if unsafe(old, new) or equipment(old) != equipment(new):
                        reason = "state"
                    elif shifted(old, new) and not result.get(k, {}).get("delegated"):
                        reason = "moved"
        if reason:
            trace.event("planning.discard", reason=reason)
            return None
        trace.event("planning.commit", goal=self.serial)
        return result

    def close(self):
        self.transition("terminal")
        for lane in self.lanes.values():
            lane.close()
        self.fast.shutdown(wait=True, cancel_futures=True)
        self.slow.shutdown(wait=True, cancel_futures=True)
        if self.future:
            trace.event("planning.discard", reason="terminal")
        self.scenes.close()
