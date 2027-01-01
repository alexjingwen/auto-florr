"""No model, browser, macOS integration or filesystem writes."""

import threading
import time
import unittest

from field import CLOCK, WAIT, Field


def until(fn):
    deadline = CLOCK() + 1.0
    while not fn():
        if CLOCK() >= deadline:
            raise AssertionError("timeout")
        time.sleep(0.002)


class Models:
    def __init__(self):
        self.started = threading.Event()
        self.finish = threading.Event()
        self.finish.set()
        self.results = []
        self.kind = "proposal"
        self.plans = 0

    def plan(self, k, data):
        self.started.set()
        self.finish.wait(0.5)
        self.plans += 1
        return dict(task="play", intent="fight", text="fight")

    def act(self, k, f, goal, idle):
        self.results.append((k, f["rev"], bool(f["reasons"])))
        packet = dict(cmd=dict(dx=1, dy=2, keys=[["Space"]] * 6), start=[10, 20], end=[11, 22])
        if self.kind != "proposal":
            packet = None
        return packet, self.kind, {}


class Cases(unittest.TestCase):
    def setUp(self):
        self.log = []
        self.models = Models()
        self.fields = []

    def tearDown(self):
        self.models.finish.set()
        for f in self.fields:
            f.stop("end")
            self.assertTrue(f.pipe.close(timeout=2))
            self.assertEqual(f.pipe.stats()["last_error"], "")

    def new(self, mode="joy", role="A"):
        f = Field(
            "task",
            role,
            mode,
            self.models,
            lambda event, **kw: self.log.append((event, kw)),
            changed=lambda a, b: abs(a - b),
        )
        self.fields.append(f)
        return f

    def frame(
        self, f, *, urgent=False, age=0, seq=None, page="page1", stable=True, xp=12, cursor=None
    ):
        d = dict(
            seq=seq or f.seq + 1,
            rev=f.rev,
            page=page,
            capture_ms=1,
            stable=stable,
            cursor=cursor if cursor is not None else f.cursor,
        )
        info = dict(
            risk={"hp": 0.65}, xp=xp, reasons=["danger"] if urgent else [], observe_ms=10, sample=0
        )
        return f.ingest(d, info, CLOCK() - age)

    def first(self, mode="joy"):
        f = self.new(mode)
        self.frame(f)
        until(lambda: f.pipe.stats()["ready"] or f.pipe.version > 0)
        if not f.pending:
            self.frame(f)
        until(lambda: f.pending)
        grant = self.frame(f)
        self.assertEqual(grant["ticket"], 1)
        return f

    def ack(self, f, ok=True):
        return f.acknowledge(
            dict(ticket=f.rev, ok=ok, count=int(ok), native_ms=0.1, cursor=[11, 22], released=True)
        )

    def test_overlap_only_in_joy(self):
        for mode, expected in [("joy", 2), ("serial", 1)]:
            f = self.first(mode)
            self.assertTrue(f.check(dict(ticket=1, page="page1"))["allow"])
            self.assertFalse(f.check(dict(ticket=2, page="page1"))["allow"])
            self.assertFalse(f.check(dict(ticket=1, page="wrong"))["allow"])
            self.assertEqual(self.frame(f, cursor=[11, 22]), {})
            if mode == "joy":
                until(lambda: f.pending)
            self.assertEqual(len(self.models.results), expected)
            self.assertEqual(self.ack(f), {})
            self.assertFalse(f.check(dict(ticket=1, page="page1"))["allow"])
            self.assertIn("stop", self.ack(f))
            self.models.results.clear()

    def test_wait_for_initial_qwen_and_no_double_send(self):
        self.models.finish.clear()
        f = self.new()
        self.frame(f)
        self.assertTrue(self.models.started.wait(0.5))
        self.frame(f)
        self.assertFalse(self.models.results)
        self.models.finish.set()
        until(lambda: f.pipe.stats()["ready"] or f.pipe.version > 0)
        if not f.pending:
            self.frame(f)
        until(lambda: f.pending)
        grant = self.frame(f)
        self.assertEqual(grant["ticket"], 1)
        self.assertFalse(f.grant())
        self.assertEqual(self.ack(f, False), {"stop": "ambiguous_receipt"})

    def test_late_plan_rejected_and_emergency_decides(self):
        self.models.finish.clear()
        f = self.new()
        self.frame(f)
        self.assertTrue(self.models.started.wait(0.5))
        self.frame(f, urgent=True)
        until(lambda: f.pending)
        self.models.finish.set()
        until(lambda: not f.pipe.stats()["planning"])
        self.assertTrue(f.pipe.stats().get("stale_plans"))
        self.assertEqual(self.models.results, [("A", 0, True)])

    def test_replan_while_acting(self):
        f = self.first()
        self.ack(f)
        self.models.started.clear()
        self.models.finish.clear()
        f.pipe.wake("interval")
        self.assertTrue(self.models.started.wait(0.5))
        self.frame(f)
        until(lambda: len(self.models.results) > 1)
        self.assertTrue(f.pipe.stats()["planning"])

    def test_revoke_on_scope_stop_and_version(self):
        for why in ("page", "urgent", "cancel", "version"):
            f = self.first()
            if why == "page":
                self.frame(f, page="new")
            elif why == "urgent":
                self.frame(f, urgent=True)
            elif why == "cancel":
                f.stop("afk")
            else:
                f.pipe.set_goal(WAIT)
            self.assertFalse(f.check(dict(ticket=1, page="page1"))["allow"])

    def test_no_replay_after_noop_or_error(self):
        for kind in ("idle", "invalid"):
            self.models.kind = kind
            f = self.new()
            self.frame(f, urgent=True)
            until(lambda: f.pipe.stats().get("waited"))
            self.assertIsNone(f.pending)
            self.assertEqual(f.idle, kind == "idle")

    def test_two_frame_review(self):
        f = self.first()
        version = f.pipe.version
        self.ack(f)
        self.frame(f, xp=18)
        self.assertEqual(f.pipe.version, version)
        self.frame(f, xp=18)
        self.assertGreater(f.pipe.version, version)
        self.assertTrue(any(event == "verify" and r["result"] == "done" for event, r in self.log))

    def test_invalid_freshness_or_order(self):
        f = self.new()
        self.assertIn("stop", self.frame(f, age=1))
        f = self.new()
        self.frame(f, seq=3)
        self.assertIn("stop", self.frame(f, seq=2))

    def test_per_role_independence(self):
        a, b = self.new(), self.new(role="B")
        self.frame(a, urgent=True)
        self.frame(b, urgent=True)
        until(lambda: a.pending and b.pending)
        a.stop("afk")
        self.assertFalse(a.grant())
        self.assertEqual(self.frame(b, urgent=True)["ticket"], 1)
        self.assertTrue(b.check(dict(page="page1", ticket=1))["allow"])


if __name__ == "__main__":
    unittest.main()
