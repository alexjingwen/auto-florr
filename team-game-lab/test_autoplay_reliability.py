import subprocess
import unittest
from unittest.mock import Mock, patch

import qwen_planner
import team_plan
import team_runtime
import team_vision


class Reliability(unittest.TestCase):
    def test_bad_envelope_is_recoverable(self):
        for bad in (None, {}, {"choices": []}, {"choices": [None]}, {"choices": [{}]},
                    {"choices": [{"message": {"content": None}}]},
                    {"choices": [{"message": {"content": "not a plan"}}]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                qwen_planner.decode_plan(bad)
        raw = '<think>{}</think>\n```json\n{"task":"wait"}\n```'
        self.assertEqual(qwen_planner.decode_plan({"choices": [{"message": {"content":raw}}]}),
                         {"task":"wait"})

    @patch('qwen_planner.send_plan')
    def test_empty_response_recovers_with_one_non_thinking_retry(self, send):
        send.side_effect = [
            ValueError('empty choices'),
            dict(brief="wait", basis="unknown", roles={"A":dict(task="wait",text="hold")},
                 strategy="hold", guide=0)]
        result = team_plan.live_decision({"A": __file__}, {}, {})
        self.assertEqual(result["roles"]["A"]["task"], "wait")
        self.assertEqual([x.args[0]["enable_thinking"] for x in send.call_args_list], [True,False])

    def test_xp_progress_is_per_player(self):
        rows = [dict(roles=dict(A='play',B='play'), score=dict(A=x,B=100),
                     terrainChange=dict(A=.01,B=.01)) for x in (20, 32, 45)]
        self.assertEqual(team_plan.stalled_roles("AB", rows), ["B"])
        rows[-1]["score"]["A"] = 0
        self.assertEqual(team_plan.stalled_roles("AB", rows), ["B"])

    def test_one_target_one_press(self):
        button = ('确认', 12, 8, 24, 16)
        def allowed(keys):
            return team_vision.verified_pointer_action(button, button, (4,10),
                        dict(dx=15, dy=0, keys=keys), [120,100])
        self.assertTrue(allowed([[],['LB'],['LB'],[]]))
        self.assertTrue(allowed([]))
        self.assertFalse(allowed([['LB'],[],['LB']]))
        self.assertFalse(allowed([['LB','LB']]))

    def test_cleanup_timeout_is_bounded(self):
        worker=Mock()
        worker.poll.return_value=None
        worker.wait.side_effect=[subprocess.TimeoutExpired('worker',5),0]
        team_runtime.stop_owned(worker)
        worker.terminate.assert_called_once_with()
        worker.kill.assert_called_once_with()
        self.assertEqual([c.kwargs for c in worker.wait.call_args_list], [{"timeout":5}]*2)
        done=Mock()
        done.poll.return_value=0
        team_runtime.stop_owned(done)
        done.terminate.assert_not_called()
        done.kill.assert_not_called()

    def test_wait_flows_through_schema_and_plan(self):
        plan = dict(task="observe", control="wait", evidence="signal", assessment="initial",
                    answer="无", mission="watch", stage="start", system="rules", route="watch", sources="无")
        p = qwen_planner.Planner(dict(name="puzzle",id="puzzle"), dict(id="mlx:lumine2"),
                                "observe", "adaptive:web:puzzle")
        p.stages=None
        p.profile={"game":"puzzle","system":"rules"}
        with patch.object(qwen_planner, 'send_plan',return_value=plan) as request:
            p.update(__file__, '{"hud":"Score 4","acceptance":{"observed":4}}')
        self.assertEqual(p.control, "wait")
        self.assertEqual(p.version, 1)
        body=request.call_args.args[0]
        schema=body["response_format"]["json_schema"]["schema"]
        self.assertEqual(schema["properties"]["control"]["enum"],["native","wait","done"])
        self.assertIn('"observed":4', body["messages"][-1]["content"][0]["text"])

    def test_minecraft_progress_scope(self):
        from game_context import GameContext
        mc = GameContext("minecraft")
        fields = dict(attempted={"A":False}, start={"A":{}}, end={"A":{}}, heading={"A":0})
        mc.remember(dict(game="minecraft", image="private", **fields))
        self.assertEqual(mc.rounds, [fields])
        other = GameContext("dock")
        other.remember(dict(game="dock", **fields))
        self.assertEqual(other.rounds,[{}])
