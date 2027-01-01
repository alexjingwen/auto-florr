"""Simulate the two verified screens without reading screenshots or using a model."""

import sys
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from field import Field
from resume import Resume, Screen


class Cases(unittest.TestCase):
    def setUp(self):
        self.logs = []
        self.f = Field(
            "task", "B", "serial", None, lambda event, **kw: self.logs.append((event, kw))
        )
        self.trial = SimpleNamespace(fields={"B": self.f}, models=None, stopping=lambda: False)
        self.m = self.trial.menu = Resume(self.trial)
        self.state = "offline"
        self.down = [["LB"], [], [], [], [], []]
        self.accept = True
        self.seq = 0
        self.path = Mock()
        self.path.read_bytes.return_value = b"png"
        self.modules = patch.dict(
            sys.modules,
            dict(
                florr_status=SimpleNamespace(classify=lambda path: self.state),
                florr_actor=SimpleNamespace(approaches_button=lambda *a: True),
                team_vision=SimpleNamespace(
                    same_button=lambda a, b: a == b, verified_pointer_action=lambda *a: self.accept
                ),
            ),
        )
        self.modules.start()
        self.reader = patch("resume.read", side_effect=self.read)
        self.infer = patch("resume.infer", side_effect=self.predict)
        self.reader.start()
        self.called = self.infer.start()

    def tearDown(self):
        self.m.close()
        self.infer.stop()
        self.reader.stop()
        self.modules.stop()
        self.f.stop("end")
        self.f.pipe.close()

    def read(self, path, state, d):
        return Screen(
            state,
            (state,),
            tuple(d["cursor"] or [5, 5]),
            d["page"],
            (20, 20),
            d["rev"],
            d["seq"],
            time.monotonic(),
        )

    def predict(self, *args):
        return dict(dx=1, dy=2, keys=self.down), dict(choice="model")

    def frame(self):
        self.seq += 1
        return self.m.on_frame(
            self.path,
            dict(
                k="B", page="same", seq=self.seq, stable=True, rev=self.f.rev, cursor=self.f.cursor
            ),
        )

    def grant(self):
        self.assertEqual(self.frame(), {})
        self.m.future.result(timeout=1)
        return self.frame()

    def ack(self, grant):
        self.assertTrue(self.m.valid(grant["ticket"], "same"))
        self.assertFalse(self.m.valid(grant["ticket"], "changed"))
        self.assertEqual(
            self.m.ack(
                dict(
                    ticket=grant["ticket"],
                    ok=True,
                    count=1,
                    released=True,
                    cursor=grant["end"],
                    native_ms=33,
                )
            ),
            {},
        )

    def test_idle_then_guest_then_field(self):
        self.ack(self.grant())
        self.assertEqual(self.frame(), {})
        self.assertEqual(self.called.call_count, 1)
        self.state = "lobby"
        self.ack(self.grant())
        self.state = "playing"
        self.assertIsNone(self.frame())
        self.assertIsNone(self.trial.menu)
        self.assertEqual(self.f.rev, 2)
        self.assertEqual(self.called.call_count, 2)

    def test_denial_never_turns_into_a_click(self):
        self.accept = False
        self.assertEqual(self.grant(), {"stop": "menu_wait_or_veto"})
        self.assertIsNone(self.m.active)

    def test_no_double_press_or_silent_correction(self):
        self.down = [["LB"], [], ["LB"], [], [], []]
        self.assertEqual(self.grant(), {"stop": "menu_wait_or_veto"})

    def test_no_interaction_with_checks(self):
        self.state = "afk"
        self.assertEqual(self.frame(), {"stop": "menu_afk"})
        self.called.assert_not_called()

    def test_stop_if_document_changed_during_thinking(self):
        self.frame()
        self.state = "lobby"
        self.assertEqual(self.frame(), {"stop": "menu_changed"})

    def test_no_duplicate_when_ack_missing(self):
        grant = self.grant()
        self.assertEqual(
            self.m.ack(dict(ticket=grant["ticket"], ok=False)), {"stop": "menu_unconfirmed"}
        )
        self.assertFalse(self.m.valid(grant["ticket"], "same"))


if __name__ == "__main__":
    unittest.main()
