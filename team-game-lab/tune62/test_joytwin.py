"""Closed-loop tests use real protocol decoding, no game or model server."""

import contextlib, json, os, threading, time, tempfile, unittest, zlib
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch
import joytwin as jt
import joy_trace as tr
import joy_mc, mc_controller, team_mc


class Turn(unittest.TestCase):
    def test_generation(self):
        now = [0.0]
        lane = jt.Lane("A", lambda: now[0])
        other = jt.Lane("B")
        one = lane.issue((1, "play"))
        self.assertEqual(other.claim(one, one.scene), "superseded")
        two = lane.issue(one.scene)
        self.assertEqual(lane.claim(one, one.scene), "newer")
        self.assertEqual(lane.claim(two, two.scene), "")
        self.assertEqual(lane.claim(two, two.scene), "duplicate")
        late = lane.issue(one.scene)
        now[0] = 2
        self.assertEqual(lane.claim(late, late.scene), "expired")
        for changed in ((2, "play"), (1, "dialog")):
            self.assertEqual(lane.claim(lane.issue(one.scene), changed), "scene")
        stale = lane.issue(one.scene)
        lane.switch("override")
        self.assertEqual(lane.claim(stale, stale.scene), "superseded")
        lane.close()
        with self.assertRaises(RuntimeError):
            lane.issue(one.scene)

    def test_stalls(self):
        for pkt, text in [({"keys": [[]]}, "空操作"), ({"keys": [["a"]]}, "重复输入")]:
            lane = jt.Lane("A")
            self.assertEqual([lane.observe("stable", pkt) for _ in range(3)], [""] * 3)
            self.assertIn(text, lane.observe("stable", pkt))
            self.assertFalse(lane.observe("new", pkt))
            for _ in range(8):
                self.assertFalse(lane.observe("stable", pkt, waiting=True))
                self.assertFalse(lane.observe("stable", pkt, held=True))
                self.assertFalse(lane.observe("stable", pkt, effect=True))
                self.assertFalse(lane.observe("stable", {"keys": [["LB"]]}))
        self.assertFalse(lane.observe("x", {}, status="done"))
        self.assertEqual(lane.observe("y", {}, status="done"), "done")

    def test_single_reader(self):
        r, w = os.pipe()
        with (
            os.fdopen(r, "rb", buffering=0) as out,
            os.fdopen(w, "wb", buffering=0) as inp,
        ):
            ctrl = mc_controller.Controller(
                SimpleNamespace(stdout=out, poll=lambda: None)
            )
            seen = []
            sent = []
            ctrl._write = sent.append
            for msg in [
                dict(type="preview", id=0),
                dict(type="preview", id=1),
                dict(type="preview", id=1),
                dict(type="inputResult", idle=False, id=1),
            ]:
                inp.write(json.dumps(msg).encode() + b"\n")
            self.assertTrue(
                ctrl.apply(dict(keys_33ms=[["w"]] * 6), preview=("name", seen.append))
            )
            self.assertEqual(seen, [dict(type="preview", id=1)])
            self.assertEqual(len(sent), 1)
            self.assertEqual(sent[0]["preview"], "name")

    def test_tape(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "1.png"
            f.write_bytes(b"raw")
            with tr.recording("test", "A", directory=tmp) as journal:
                tr.frame("capture", "A", f)
                tr.vision(
                    lambda *a, **k: dict(
                        action={},
                        reasoning_content="not_public",
                        raw="<think>not_public</think>OK",
                    ),
                    None,
                    dict(frames=[f], instruction="goal"),
                    1,
                )
            self.assertEqual(tr.verify(journal.dir)["unique"], 1)
            with (journal.dir / "events.pack").open("rb") as src:
                for e in map(
                    json.loads, (journal.dir / "replay.jsonl").read_bytes().splitlines()
                ):
                    d = src.read(e["size"])
                    if e["encoding"] == "json.z":
                        self.assertNotIn(b"not_public", zlib.decompress(d))

    def test_planner_change(self):
        with tempfile.TemporaryDirectory() as folder:
            e = joy_mc.Engine("A", folder)
            p = Path(folder) / "v.png"
            p.write_bytes(b"first")
            try:
                for change in (
                    "life",
                    "activeWindow",
                    "inventory",
                    "goal",
                    "mission",
                    "pos",
                ):
                    state = dict(
                        life=1,
                        health=20,
                        activeWindow=None,
                        pos=dict(x=0),
                        inventory=[],
                    )
                    views = dict(A=dict(state=state, path=str(p)))
                    e.start_plan(
                        views,
                        "old",
                        lambda v: dict(A=dict(task="play", route=dict(kind="craft"))),
                    )
                    if change == "goal":
                        e.transition("cancel")
                    else:
                        state[change] = dict(x=1) if change == "pos" else 3
                    self.assertIsNone(
                        e.collect(
                            views, "new" if change == "mission" else "old", lambda: None
                        )
                    )
            finally:
                e.close()

    def test_two_clocks(self):
        import numpy as np
        import cv2
        import retrieve56

        pic = cv2.imencode(".png", np.zeros((340, 400, 3), np.uint8))[1].tobytes()
        state = dict(
            health=20,
            food=20,
            life=1,
            gameMode="survival",
            inventory=[],
            gear={},
            selected=None,
            safety=dict(wet=False, night=False, escaping=False),
            options=[],
            pos=dict(x=1, y=0, z=1),
            yaw=0,
        )
        action = dict(keys_33ms=[["w"]] * 6, mouse={})
        records = []
        start = threading.Event()
        finish = threading.Event()

        class Controller:
            last_input = {}

            def stop(self):
                records.append("stopped")

            def render_view(self, path):
                path.write_bytes(pic)
                return dict(path=str(path), state=state.copy())

            def _request(self, cmd, timeout):
                return dict(data=state.copy())

            def apply(self, act, preview=None):
                if not act:
                    records.append("release")
                    self.last_input = {"held": []}
                    return []
                records.append("input")
                if preview:
                    dest, accept = preview
                    dest.write_bytes(pic)
                    accept(
                        dict(
                            path=str(dest), state=state.copy(), offsetMs=66, captureMs=2
                        )
                    )
                    if not start.wait(1):
                        raise AssertionError("next inference did not start")
                time.sleep(0.025)
                records.append("receipt")
                self.last_input = dict(held=["w"], applied=True)
                return [self.last_input]

        def predict(k, v, r, prior):
            records.append("infer")
            if "ahead" in str(v["path"]):
                start.set()
            time.sleep(0.012)
            return dict(action=action)

        def plan(*args, **kw):
            records.append("plan")
            if records.count("plan") > 1:
                time.sleep(0.12)
                finish.set()
            return dict(
                A=dict(
                    task="play",
                    text="goal",
                    delegated=True,
                    views=3,
                    verify="see a change",
                )
            )

        with tempfile.TemporaryDirectory() as folder, contextlib.ExitStack() as st:
            rec = tr.recording
            st.enter_context(
                patch.dict(
                    os.environ,
                    AUTOPLAY_JOYTWIN="1",
                    AUTOPLAY_FIELD_VISION="0",
                    AUTOPLAY_PROGRESS="0",
                )
            )
            st.enter_context(
                patch.object(
                    tr, "recording", lambda *args: rec(*args, directory=folder)
                )
            )
            st.enter_context(
                patch.object(
                    team_mc.team_runtime,
                    "session",
                    lambda *a, **kw: contextlib.nullcontext({"A": 1}),
                )
            )
            for name, value in [
                ("admission", (False, 0)),
                ("mc_controller.start", Controller()),
                ("game_context.previous", []),
                ("recent_feedback", []),
                ("visited", []),
                ("qwen.BackgroundGuide", None),
                ("mc_guide.guide_snapshot", None),
                ("game_skill.load", ("x",)),
                ("team_runtime.check_memory", None),
                ("team_vision.log", None),
                ("team_vision.review_sample", None),
                ("publish_view", None),
                ("team_vision.training_storage.mc", None),
            ]:
                st.enter_context(patch("team_mc." + name, return_value=value))
            st.enter_context(patch.object(retrieve56, "library", return_value={}))
            st.enter_context(patch.object(team_mc, "plan", plan))
            st.enter_context(patch.object(team_mc, "predict_step", predict))
            result = team_mc.run(1, 4, 25901)
            self.assertEqual(result["inputs"], 4, records)
            self.assertTrue(finish.is_set())
            self.assertEqual(records.count("infer"), 4, records)
            self.assertLess(
                records.index("infer", records.index("input")), records.index("receipt")
            )
            self.assertEqual(records[-2:], ["release", "stopped"])
            self.assertNotIn("release", records[records.index("input"):records.index("input",records.index("input")+1)])
            self.assertIn("release", records[records.index("receipt"):len(records)-2])
            root = next((Path(folder) / "joytwin").iterdir())
            self.assertEqual(tr.verify(root)["reason"], "complete")
            ev = [
                json.loads(row)["event"]
                for row in (root / "replay.jsonl").read_bytes().splitlines()
            ]
            self.assertIn(
                "input", ev[ev.index("planning.start") : ev.index("planning.result")]
            )
            self.assertIn("planning.commit", ev)


if __name__ == "__main__":
    unittest.main()
