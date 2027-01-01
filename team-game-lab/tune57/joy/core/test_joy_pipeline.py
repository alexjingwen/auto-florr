"""Standard-library concurrency tests. No model, network, browser or game."""
import contextvars
import gc
import threading
import time
import unittest
import weakref

if __package__:
    from .joy_pipeline import Action, Frame, JoyPipeline, Plan
else:
    from joy_pipeline import Action, Frame, JoyPipeline, Plan


def frame(seq, *, role="A", task="job", life=1, screen="world", data=None, **kw):
    return Frame(task, role, seq, life, screen, data, **kw)


def until(test):
    deadline = time.monotonic() + 2
    while not test():
        if time.monotonic() >= deadline:
            raise AssertionError("timed out waiting for worker")
        time.sleep(.001)


class PipelineTests(unittest.TestCase):
    def make(self, **kw):
        self.sent, self.released = [], []
        args = dict(plan=None, decide=lambda v: Action(v.frame.seq),
                    apply=lambda v, a: self.sent.append(a.payload),
                    release=self.released.append, frame_ttl=5.)
        p = JoyPipeline("job", "A", "seed", **{**args, **kw})
        self.addCleanup(lambda: self.assertTrue(p.close()))
        return p

    def test_slow_plan_does_not_stop_fast_ticks_or_replace_active_decision(self):
        entered, finish = threading.Event(), threading.Event()
        seen = []

        def plan(view):
            entered.set()
            finish.wait(2)
            return Plan({"kind": "new"}, "phase2")

        def decide(view):
            seen.append((view.goal, view.phase, view.version))
            if view.frame.seq == 3:
                finish.set()
                until(lambda: pipe.stats()["ready"])
                seen.append(view.cancelled())
            return Action(view.frame.seq)

        pipe = self.make(plan=plan, decide=decide)
        self.addCleanup(finish.set)
        pipe.tick(frame(1))
        self.assertTrue(entered.wait(2))
        pipe.tick(frame(2))
        pipe.tick(frame(3))
        pipe.tick(frame(4))
        self.assertEqual(self.sent, [1, 2, 3, 4])
        self.assertEqual(seen, [("seed", "", 0)] * 3 +
                         [False, ({"kind": "new"}, "phase2", 1)])
        self.assertIn("plan", self.released)

    def test_latest_slot_is_bounded_during_backend_io(self):
        class Blob:
            pass

        live = weakref.WeakSet()
        started, go = threading.Event(), threading.Event()

        def apply(view, action):
            self.sent.append(action.payload)
            if action.payload == 0:
                started.set()
                go.wait(3)
                self.sent.append(view.cancelled())

        p = self.make(apply=apply)
        self.addCleanup(go.set)
        p.submit(frame(0))
        self.assertTrue(started.wait(2))
        for i in range(1, 5001):
            blob = Blob()
            blob.buffer = bytearray(4096)
            live.add(blob)
            self.assertTrue(p.submit(frame(i, data=blob)))
        gc.collect()
        self.assertEqual(len(live), 1)
        self.assertEqual(p.stats()["queued"], 1)
        self.assertEqual(p.stats()["overwritten"], 4999)
        go.set()
        until(lambda: p.stats().get("applied", 0) == 2)
        self.assertEqual(self.sent, [0, False, 5000])
        del blob
        self.assertTrue(p.close())
        gc.collect()
        self.assertEqual(len(live), 0)

    def test_role_isolation_contextvars_and_sync_thread_affinity(self):
        slot = contextvars.ContextVar("slot", default="none")
        caller = threading.get_ident()
        observations = []
        both = threading.Barrier(2)

        def planner(v):
            both.wait(2)
            observations.append(("plan", v.frame.role, slot.get(), threading.get_ident()))
            slot.set("planner-only")
            return None

        def decide(v):
            observations.append(("act", v.frame.role, slot.get(), threading.get_ident()))
            return Action(v.frame.seq)

        ps = []
        for role in ("A", "B"):
            p = JoyPipeline("job", role, {"kind": "delegate"}, plan=planner,
                            decide=decide, apply=lambda v, a: None,
                            release=lambda reason, r=role: observations.append(
                                ("release", r, slot.get(), threading.get_ident())))
            self.addCleanup(p.close)
            ps.append(p)
            token = slot.set(role)
            try:
                self.assertTrue(p.tick(frame(1, role=role)))
            finally:
                slot.reset(token)
        until(lambda: len(observations) == 4)
        for p in ps:
            self.assertTrue(p.close())
        self.assertEqual(len(observations), 6)
        for kind, role, value, thread in observations:
            self.assertEqual(value, role)
            self.assertEqual(thread == caller, kind != "plan")
        self.assertEqual(slot.get(), "none")

    def test_source_age_life_and_duplicate_guards(self):
        p = self.make(clock=lambda: 10., frame_ttl=1.)
        self.assertTrue(p.tick(frame(10, at=9.8, version=0)))
        for f in [frame(11, task="other", at=10.), frame(11, role="B", at=10.),
                  frame(10, at=10.), frame(9, at=10.), frame(11, at=9.7),
                  frame(11, at=10.1), frame(11, at=float("nan")), frame(11, at=5.),
                  frame(11, at=10., version=1), frame(11, at=10., life=0),
                  frame(11, at=10., screen=""), frame(11, at=10., urgent=1)]:
            self.assertFalse(p.tick(f))
        self.assertEqual(p.set_goal("new"), 1)
        self.assertFalse(p.tick(frame(11, at=10., version=0)))
        self.assertTrue(p.tick(frame(11, at=10., version=1)))
        self.assertEqual(self.sent, [10, 11])
        with self.assertRaises(RuntimeError):
            p.submit(frame(12, at=10.))

    def test_concurrent_duplicate_producers_dispatch_exactly_once(self):
        p = self.make()
        start = threading.Barrier(9)
        results = []

        def submit():
            start.wait(2)
            results.append(p.submit(frame(1)))

        threads = [threading.Thread(target=submit) for _ in range(8)]
        for t in threads:
            t.start()
        start.wait(2)
        for t in threads:
            t.join(2)
        until(lambda: self.sent == [1])
        self.assertEqual(sorted(results), [False] * 7 + [True])
        self.assertEqual(p.stats()["rejected"], 7)

    def test_urgent_life_and_screen_preempt_inflight_decisions(self):
        for changed in (dict(urgent=True), dict(life=2), dict(screen="dialog")):
            with self.subTest(changed=changed):
                ready, go = threading.Event(), threading.Event()
                cancelled = []

                def decide(v):
                    if v.frame.seq == 1:
                        ready.set()
                        go.wait(2)
                        cancelled.append(v.cancelled())
                    return Action(v.frame.seq)

                p = self.make(decide=decide)
                self.addCleanup(go.set)
                self.assertTrue(p.submit(frame(1)))
                self.assertTrue(ready.wait(2))
                self.assertTrue(p.submit(frame(2, **changed)))
                go.set()
                until(lambda: self.sent == [2])
                self.assertEqual(cancelled, [True])
                self.assertIn("urgent" if "urgent" in changed else "scope", self.released)
                self.assertTrue(p.close())

    def test_wake_supersedes_slow_result_and_urgent_suppresses_planner(self):
        ready, go = threading.Event(), threading.Event()
        reasons = []

        def plan(v):
            reasons.append(v.reason)
            if len(reasons) == 1:
                ready.set()
                go.wait(2)
                return Plan("stale")
            return Plan("fresh")

        p = self.make(plan=plan, decide=lambda v: Action(v.goal))
        self.addCleanup(go.set)
        p.tick(frame(1))
        self.assertTrue(ready.wait(2))
        p.wake("blocked")
        go.set()
        until(lambda: p.stats()["ready"])
        self.assertEqual(reasons, ["start", "blocked"])
        self.assertEqual(p.stats()["stale_plans"], 1)
        p.tick(frame(2, urgent=True))
        self.assertFalse(p.stats()["ready"])
        p.tick(frame(3, urgent=True))
        self.assertEqual(reasons, ["start", "blocked"])
        self.assertEqual(self.sent, ["seed"] * 3)
        p.tick(frame(4))
        until(lambda: p.stats()["ready"])
        p.tick(frame(5))
        self.assertEqual(self.sent[-1], "fresh")

    def test_verification_needs_post_receipt_frame(self):
        applying, finish = threading.Event(), threading.Event()
        checked = []

        def apply(v, a):
            self.sent.append(a.payload)
            applying.set()
            finish.wait(2)
            return "receipt"

        def verify(v, a, receipt):
            checked.append((v.frame.seq, a.payload, receipt))
            return "wait" if v.frame.seq == 3 else "done"

        p = self.make(decide=lambda v: Action(v.frame.seq, verify=True),
                      apply=apply, verify=verify)
        self.addCleanup(finish.set)
        p.submit(frame(1))
        self.assertTrue(applying.wait(2))
        p.submit(frame(2))
        finish.set()
        until(lambda: p.stats().get("pre_receipt") == 1)
        self.assertEqual(checked, [])
        p.submit(frame(3))
        until(lambda: p.stats().get("verify_wait") == 1)
        self.assertTrue(p.stats()["verifying"])
        p.submit(frame(4))
        until(lambda: p.stats().get("done") == 1)
        self.assertFalse(p.stats()["verifying"])
        self.assertEqual(checked, [(3, 1, "receipt"), (4, 1, "receipt")])
        self.assertEqual(self.sent, [1])
        p.submit(frame(5))
        until(lambda: self.sent == [1, 5])

    def test_done_and_blocked_wake_planning_without_repeating_action(self):
        for result in ("done", "blocked"):
            with self.subTest(result=result):
                reasons = []
                p = self.make(plan=lambda v: reasons.append(v.reason),
                              decide=lambda v: Action(v.frame.seq, verify=True),
                              verify=lambda *_: result)
                p.tick(frame(1))
                p.tick(frame(2))
                until(lambda: result in reasons)
                self.assertEqual(self.sent, [1])
                p.tick(frame(3))
                self.assertEqual(self.sent, [1, 3])
                self.assertTrue(p.close())

    def test_verify_timeout_fails_closed_and_old_capture_is_not_evidence(self):
        now = [1.]
        p = self.make(clock=lambda: now[0], verify_timeout=.5,
                      decide=lambda v: Action(v.frame.seq, verify=True),
                      verify=lambda *_: "done")
        p.tick(frame(1, at=.5))
        p.tick(frame(2, at=.8))
        self.assertTrue(p.stats()["verifying"])
        now[0] = 2.
        p.tick(frame(3, at=2.))
        self.assertEqual(p.stats()["blocked"], 1)
        self.assertEqual(self.sent, [1])

    def test_cancel_rearm_idle_invalid_verifier_and_ttl(self):
        now = [1.]

        def decide(v):
            if v.frame.seq == 3:
                now[0] = 3.
            return Action(v.frame.seq, verify=v.frame.seq == 4)

        p = self.make(decide=decide, frame_ttl=1., clock=lambda: now[0])
        p.tick(frame(1, at=1.))
        self.assertTrue(p.cancel())
        self.assertFalse(p.tick(frame(2, at=1.)))
        self.assertIn("cancel", self.released)
        p.set_goal("resume")
        p.tick(frame(3, at=1.))
        p.tick(frame(4, at=3.))
        self.assertEqual(self.sent, [1])
        self.assertEqual(p.stats()["stale_actions"], 1)
        self.assertEqual(p.stats()["errors"], 1)

    def test_timeout_shutdown_cannot_commit_late_action_or_plan(self):
        started = threading.Barrier(3)
        finish = threading.Event()

        def wait(v):
            started.wait(2)
            finish.wait(2)
            return "late"

        p = self.make(plan=lambda v: Plan(wait(v)), decide=lambda v: Action(wait(v)))
        self.addCleanup(finish.set)
        p.submit(frame(1))
        started.wait(2)
        self.assertFalse(p.close(timeout=.01))
        self.assertFalse(p.submit(frame(2)))
        finish.set()
        self.assertTrue(p.close())
        self.assertTrue(p.close())
        self.assertEqual(self.released, ["close"])
        self.assertEqual(self.sent, [])
        self.assertEqual(p.stats()["stale_plans"], 1)

    def test_release_failure_requires_rearm_and_release_retry(self):
        def release(reason):
            self.released.append(reason)
            if len(self.released) == 1:
                raise RuntimeError("offline")

        p = self.make(release=release)
        p.tick(frame(1))
        p.cancel()
        self.assertTrue(p.stats()["release_failed"])
        self.assertFalse(p.tick(frame(2)))
        p.set_goal("clean")
        self.assertFalse(p.stats()["release_failed"])
        self.assertTrue(p.tick(frame(3)))
        self.assertEqual(self.sent, [1, 3])

    def test_apply_exception_releases_and_async_idle_watchdog(self):
        def apply(v, a):
            if a.payload == 1:
                raise RuntimeError("partial input")
            self.sent.append(a.payload)

        p = self.make(apply=apply, frame_ttl=.2)
        p.submit(frame(1))
        until(lambda: "blocked" in self.released)
        self.assertEqual(p.stats()["errors"], 1)
        p.submit(frame(2))
        until(lambda: "idle" in self.released)
        self.assertEqual(self.sent, [2])

    def test_scope_change_reverts_adopted_stage_to_standing_goal(self):
        for change in (dict(urgent=True), dict(life=2), dict(screen="dialog")):
            with self.subTest(change=change):
                p = self.make(plan=lambda v: Plan("once", "old") if v.frame.seq == 1 else None,
                              decide=lambda v: Action((v.goal, v.phase)))
                p.set_goal("standing", "base")
                p.tick(frame(1))
                until(lambda: p.stats()["ready"])
                p.tick(frame(2))
                self.assertEqual(self.sent[-1], ("once", "old"))
                p.tick(frame(3, **change))
                self.assertEqual(self.sent[-1], ("standing", "base"))
                self.assertEqual(p.stats()["restored"], 1)
                self.assertTrue(p.close())

    def test_expired_slow_plan_replaced_by_one_on_fresher_frame(self):
        waiting, go = threading.Event(), threading.Event()
        now = [1.]

        def plan(view):
            if view.frame.seq == 1:
                waiting.set()
                go.wait(2)
            return Plan(view.frame.seq)

        p = self.make(clock=lambda: now[0], plan_ttl=2., plan=plan,
                      decide=lambda v: Action(v.goal))
        self.addCleanup(go.set)
        p.tick(frame(1, at=1.))
        self.assertTrue(waiting.wait(2))
        now[0] = 4.
        p.tick(frame(2, at=4.))
        go.set()
        until(lambda: p.stats()["ready"])
        p.tick(frame(3, at=4.))
        self.assertEqual(self.sent, ["seed", "seed", 2])
        self.assertEqual(p.stats()["stale_plans"], 1)

    def test_slow_input_does_not_skip_verification_on_frame_expiry(self):
        now = [1.]

        def apply(view, action):
            now[0] += 5.
            self.sent.append(action.payload)

        p = self.make(clock=lambda: now[0], frame_ttl=1., apply=apply,
                      decide=lambda v: Action(v.frame.seq, verify=True),
                      verify=lambda *_: "done")
        p.tick(frame(1, at=1.))
        self.assertTrue(p.stats()["verifying"])
        p.tick(frame(2, at=6.))
        self.assertEqual(p.stats()["done"], 1)
        self.assertEqual(self.sent, [1])

    def test_cancel_during_application_serializes_release_on_the_actor_thread(self):
        started = threading.Event()
        finish = threading.Event()
        events = []

        def apply(view, action):
            events.append(("enter", threading.get_ident()))
            started.set()
            finish.wait(2)
            events.append((view.cancelled(), threading.get_ident()))

        p = self.make(apply=apply,
                      release=lambda reason: events.append((reason, threading.get_ident())))
        self.addCleanup(finish.set)
        p.submit(frame(1))
        self.assertTrue(started.wait(2))
        p.cancel()
        self.assertEqual(len(events), 1)
        finish.set()
        until(lambda: len(events) == 3)
        self.assertEqual([x[0] for x in events], ["enter", True, "cancel"])
        self.assertEqual(len({x[1] for x in events}), 1)

    def test_sync_interrupt_propagates_after_release_and_clears_ownership(self):
        def interrupt(*args):
            raise KeyboardInterrupt

        p = self.make(apply=interrupt)
        with self.assertRaises(KeyboardInterrupt):
            p.tick(frame(1))
        self.assertEqual(self.released, ["interrupt"])
        self.assertTrue(p.stats()["closed"])
        self.assertFalse(p.stats()["busy"])
        self.assertTrue(p.close())

    def test_expired_adopted_stage_cannot_apply_or_survive_into_next_frame(self):
        now = [1.]

        def decide(v):
            if v.frame.seq == 3:
                now[0] = 4.
            return Action(v.goal)

        p = self.make(clock=lambda: now[0], plan_ttl=2., decide=decide,
                      plan=lambda v: Plan("once") if v.frame.seq == 1 else None)
        p.tick(frame(1, at=1.))
        until(lambda: p.stats()["ready"])
        p.tick(frame(2, at=1.))
        p.tick(frame(3, at=1.))
        p.tick(frame(4, at=4.))
        self.assertEqual(self.sent, ["seed", "once", "seed"])
        self.assertEqual(p.stats()["stale_actions"], 1)
        self.assertEqual(p.stats()["restored"], 1)

    def test_completed_advice_is_retired_before_next_decision(self):
        p = self.make(plan=lambda v: Plan("once") if v.frame.seq == 1 else None,
                      decide=lambda v: Action(v.goal, verify=v.goal == "once"),
                      verify=lambda *_: "done")
        p.tick(frame(1))
        until(lambda: p.stats()["ready"])
        for i in (2, 3, 4):
            p.tick(frame(i))
        self.assertEqual(self.sent, ["seed", "once", "seed"])
        self.assertEqual(p.stats()["done"], 1)


def stress(rounds=20):
    """Run in a fresh interpreter to check for leaked threads after every suite."""
    import resource
    import sys

    start = time.monotonic()
    before = set(threading.enumerate())
    total = 0
    for _ in range(rounds):
        report = unittest.TestResult()
        unittest.defaultTestLoader.loadTestsFromTestCase(PipelineTests).run(report)
        if not report.wasSuccessful():
            raise AssertionError((report.errors, report.failures))
        gc.collect()
        extra = set(threading.enumerate()) - before
        if extra:
            raise AssertionError(f"threads left running: {extra}")
        total += report.testsRun
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    mib = rss / (1024 ** 2 if sys.platform == "darwin" else 1024)
    print(dict(rounds=rounds, passed=total, extra_threads=0, rss_mib=round(mib, 2),
               seconds=round(time.monotonic() - start, 3)))


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["--stress"]:
        stress()
    else:
        unittest.main()
