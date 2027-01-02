"""Versioned delegation for native AutoPlay actions, with one owner per role.

Only the owner thread may submit input. Planners, encoders and speculative
actors return values. None receives an input device or an action callback.
"""

from __future__ import annotations
import contextvars
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import joy_trace as trace


def enabled(game="minecraft"):
    import training_storage

    switch = os.getenv("AUTOPLAY_JOYTWIN", "auto")
    if switch == "0" or (Path.home() / ".dsh/team-game/joytwin.disabled").exists():
        return False
    return switch == "1" or (game == "minecraft" and bool(training_storage.config()))


@dataclass(frozen=True)
class Ticket:
    owner: object
    goal: int
    seq: int
    scene: tuple
    at: float


class Lane:
    """One intent epoch, at most one outstanding action and a bounded progress history."""

    def __init__(self, slot, clock=time.monotonic):
        self.slot = slot
        self.clock = clock
        self.owner = object()
        self.serial = self.goal = self.accepted = 0
        self.closed = False
        self.lock = threading.RLock()
        self.reset()

    def reset(self):
        self.signature = None
        self.repeats = 0
        self.help = ""
        self.confirmed = None

    def switch(self, reason):
        with self.lock:
            self.goal += 1
            self.reset()
            trace.event("epoch", slot=self.slot, goal=self.goal, reason=reason)
            return self.goal

    def issue(self, scene):
        with self.lock:
            if self.closed:
                raise RuntimeError("closed")
            self.serial += 1
            return Ticket(self.owner, self.goal, self.serial, scene, self.clock())

    def claim(self, t, scene, ttl=1.5):
        with self.lock:
            why = ""
            elapsed = self.clock() - t.at
            if self.closed or t.owner is not self.owner or t.goal != self.goal:
                why = "superseded"
            elif t.seq != self.serial or t.seq <= self.accepted:
                why = "duplicate" if t.seq <= self.accepted else "newer"
            else:
                self.accepted = t.seq
                if t.scene != scene:
                    why = "scene"
                elif not 0 <= elapsed <= ttl:
                    why = "expired"
            trace.event(
                "arbitrate",
                slot=self.slot,
                goal=t.goal,
                seq=t.seq,
                age_ms=round(elapsed * 1000, 2),
                reason=why or "accepted",
            )
            return why

    def observe(
        self, frame, packet, *, effect=False, waiting=False, held=False, status=None
    ):
        """Two corroborating observations wake planning. Never prescribe a replacement action."""
        if waiting or effect or held or packet is None:
            self.reset()
            return ""
        keys = packet.get("keys", packet.get("keys_33ms", []))
        mouse = packet.get("mouse", packet)
        if any(
            str(k).lower() in ("lb", "rb", "lmb", "rmb")
            for group in keys
            for k in group
        ):
            self.reset()
            return ""
        empty = not (any(keys) or any(mouse.get(k) for k in ("dx", "dy", "wheel")))
        sig = (frame, str(keys), tuple(mouse.get(k, 0) for k in ("dx", "dy", "wheel")))
        self.repeats = self.repeats + 1 if self.signature == sig else 1
        self.signature = sig
        hint = "同画面连续空操作" if empty else "重复输入后画面和进度未变"
        signal = (
            status
            if status in ("done", "help")
            else hint
            if self.repeats >= 3
            else None
        )
        self.help = signal if signal and signal == self.confirmed else ""
        self.confirmed = signal
        trace.event(
            "feedback",
            slot=self.slot,
            goal=self.goal,
            count=self.repeats,
            empty=empty,
            wake=self.help,
        )
        return self.help

    def close(self):
        with self.lock:
            self.closed = True
            self.switch("closed")


def submit(pool, fn, *args):
    return pool.submit(contextvars.copy_context().run, fn, *args)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def changed_region(old, image):
    """A connected visual change can prompt a mask, never a click or movement."""
    import cv2
    import numpy as np

    if old is None or image is None or old.shape != image.shape:
        return None
    delta = cv2.cvtColor(cv2.absdiff(image, old), cv2.COLOR_BGR2GRAY)
    if int(delta.max()) < 12:
        return None
    threshold, _ = cv2.threshold(delta, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    binary = (delta > max(12, threshold)).astype(np.uint8)
    if binary.mean() > 0.45:
        return None
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    _, _, stats, _ = cv2.connectedComponentsWithStats(binary)
    proposals = []
    for x, y, w, h, n in stats[1:].tolist():
        if 0.002 <= n / delta.size <= 0.32 and n / (w * h) >= 0.15:
            proposals.append((n, [x, y, x + w, y + h]))
    return max(proposals)[1] if proposals else None


class Latest:
    """One process-wide vision service per run. One replaceable pending frame per role."""

    def __init__(self, service):
        self.service = service
        self.lock = threading.Lock()
        self.changed = threading.Condition(self.lock)
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="scene")
        self.active = False
        self.closed = False
        self.waiting = {}
        self.current = {}
        self.cache = {}
        self.mask_history = {}
        self.refine_at = 0.0
        self.fault = None

    def offer(self, slot, scope, data):
        tag = (scope, digest(data))
        with self.lock:
            if self.fault:
                raise self.fault
            if self.closed:
                return
            if self.current.get(slot) == tag:
                hit = self.cache.get(slot)
                if hit and hit[0] == tag:
                    # The image is identical to the last observation. Do not keep
                    # reporting an old change mask as a new visual change.
                    self.cache[slot] = (tag, hit[1], 1.0, 0.0, hit[4], None)
                    trace.event("scene.reuse", slot=slot, image=tag[1], similarity=1.0)
                return
            self.mask_history.pop(slot, None)
            self.current[slot] = tag
            self.changed.notify_all()
            if slot in self.waiting:
                trace.event(
                    "scene.skipped",
                    slot=slot,
                    reason="replaced",
                    image=self.waiting[slot][0][1],
                )
            self.waiting[slot] = (tag, data)
            if not self.active:
                self.active = True
                submit(self.pool, self._drain)

    def _drain(self):
        import cv2, numpy as np

        try:
            while True:
                with self.lock:
                    if self.closed or not self.waiting:
                        self.active = False
                        return
                    slot = next(iter(self.waiting))
                    tag, raw = self.waiting.pop(slot)
                    prev = self.cache.get(slot)
                start = time.monotonic()
                im = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
                vector = region = None
                scaled = (
                    cv2.resize(im, (336, 336), interpolation=cv2.INTER_AREA)
                    if im is not None
                    else None
                )
                proposal = None
                if (
                    prev
                    and prev[0][0] == tag[0]
                    and start >= self.refine_at
                    and os.getenv("AUTOPLAY_SCENE_SEGMENT", "1") != "0"
                ):
                    proposal = changed_region(prev[4], scaled)
                if proposal:
                    self.refine_at = start + 8
                    trace.event(
                        "scene.proposal",
                        slot=slot,
                        image=tag[1],
                        prior=prev[0][1],
                        box=proposal,
                    )
                    result = self.service.scene(scaled, proposal)
                    if result is not None:
                        vector, region = result
                elif scaled is not None:
                    vector = self.service.scene(scaled)
                elapsed = round((time.monotonic() - start) * 1000, 2)
                with self.lock:
                    fresh = not self.closed and self.current.get(slot) == tag
                    score = None
                    if vector is not None and fresh:
                        if prev and prev[0][0] == tag[0]:
                            score = round(
                                float(np.clip(np.dot(vector, prev[1]), -1, 1)), 4
                            )
                        self.cache[slot] = (tag, vector, score, elapsed, scaled, region)
                        if region and region.get("accepted"):
                            self.mask_history[slot] = (tag, time.monotonic(), region["area"])
                    elif vector is None and fresh:
                        self.current.pop(slot, None)
                    self.changed.notify_all()
                    trace.event(
                        "scene.result",
                        slot=slot,
                        image=tag[1],
                        fresh=fresh,
                        ms=elapsed,
                        similarity=score,
                        available=vector is not None,
                        segment=region,
                    )
        except Exception as exc:
            with self.lock:
                self.fault = exc
                self.active = False
                self.changed.notify_all()

    def evidence(self, slot, scope, raw, wait=0.0):
        tag = (scope, digest(raw))
        with self.changed:
            if wait > 0:
                self.changed.wait_for(lambda: self.closed or self.fault or
                    self.current.get(slot) != tag or
                    self.cache.get(slot, (None,))[0] == tag, timeout=wait)
            if self.closed or self.current.get(slot) != tag:
                return None
            found = self.cache.get(slot)
            if found and found[0] == tag and found[2] is not None:
                cue = dict(
                    模型="DINOv2-S",
                    与前次画面余弦相似度=found[2],
                    说明="仅供比较场景，进展以位移、库存和回执为准",
                )
                if found[5] and found[5].get("accepted"):
                    cue["SAM2.1局部变化区域占画面比例"] = found[5]["area"]
                else:
                    # Only the bit-identical current image, never a different
                    # frame, role or scene. Do not count reuse as another change.
                    history = self.mask_history.get(slot)
                    if history and history[0] == tag:
                        age = time.monotonic() - history[1]
                        if 0 <= age <= 12:
                            cue["SAM2.1同帧首次出现时的历史区域"] = {
                                "占比": history[2], "距今秒": round(age, 2),
                                "说明": "同一画面的既有记录，不代表新的变化",
                            }
                return cue
        return None

    def close(self):
        with self.lock:
            self.closed = True
            self.waiting.clear()
            self.changed.notify_all()
        self.pool.shutdown(wait=True, cancel_futures=True)
        self.service.close()
        self.cache.clear()
        self.mask_history.clear()
        if self.fault:
            raise self.fault
