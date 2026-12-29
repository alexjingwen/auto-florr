import unittest
from unittest.mock import patch
import action_memory, models, team_vision, florr_actor


class ExtraInputs(unittest.TestCase):
    def test_slices(self):
        src = [["w", "LSHIFT"], [], ["lmb"], ["lmb"], ["lmb"], ["KeyInvalid"]]
        self.assertIsNone(models._norm_intent({"keys_33ms": src}))
        src[-1] = ["1", "RMB"]
        a = models._norm_intent({"keys_33ms": src})
        self.assertEqual(
            a["keys_33ms"], [["w", "Shift"], [], ["LB"], ["LB"], ["LB"], ["1", "RB"]]
        )
        self.assertEqual(models._norm_intent(a), a)
        self.assertEqual(team_vision.packet(a)["keys"][0], ["Shift", "w"])

    def test_wheel(self):
        feedback = action_memory.Feedback()
        feedback.observe({"mouse": {"wheel": 1}}, "wheel")
        self.assertFalse(feedback.idle)
        self.assertIn("wheel", feedback.failed)

    def test_skill_buttons(self):
        req = {"moves": [[8, 2]], "buttons": [None, "Shift", "RB", "LB"]}
        raw = action_memory.steering_paths(req)
        self.assertEqual(len(raw), 7)
        with self.assertRaises(ValueError):
            action_memory.steering_paths(dict(req, buttons=["Cmd"]))

    @patch("florr_actor.Path.is_file", return_value=True)
    @patch("florr_actor.team_vision.predict_button")
    @patch("florr_actor.team_runtime.infer")
    def test_two_independent_proposals(self, infer, native, enabled):
        def proposal(dx, key="LB"):
            return dict(mouse=dict(dx=dx, dy=0), keys_33ms=[[key], []])

        alt = dict(action=proposal(45), diagnostics=dict(reader="glyph30"))
        primary = dict(
            action=proposal(-25),
            diagnostics=dict(buttonHead=226, reader="link29", alternate=alt),
        )
        infer.return_value = primary
        args = ("A", "full.png", ("确定", 60, 20, 40, 30), [30, 30], [160, 90], False)
        out = florr_actor.menu_step(*args, {})
        self.assertIs(out["action"], alt["action"])
        self.assertEqual(out["diagnostics"]["reader"], "glyph30")
        native.assert_not_called()
        for bad in [proposal(1), proposal(45, "RB"), proposal(45, "Shift")]:
            alt["action"] = bad
            self.assertIs(florr_actor.menu_step(*args, {}), native.return_value)
        self.assertEqual(native.call_count, 3)
