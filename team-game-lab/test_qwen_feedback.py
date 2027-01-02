import unittest
from unittest.mock import Mock,patch
import mc_controller as mc
import qwen_planner as q
import desktop_play as dp

class FeedbackTests(unittest.TestCase):
    def test_inventory_evidence(self):
        self.assertIsNone(q.inventory_delta(None,[["a",50]]))
        self.assertEqual(q.inventory_delta([["a",50]],[["a",20],["a",30]]),{})
        self.assertEqual(q.inventory_delta([["a",50]],[["a",49],["b",1]]),{"a":-1,"b":1})

    def test_repeat_is_not_new_version(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td, patch.object(q,"CACHE",Path(td)):
            planner=q.Planner({"id":"g","name":"G"},{"id":"mlx:lumine2"},"play","agent-v1")
            planner.profile={"game":"G","system":"rules"}
            frame = q.CACHE / "frame"
            frame.write_bytes(b"fixture")
            if planner.stages: planner.stages.bind(planner, {})
            planner.task="original"
            planner.version=7
            with patch.object(q,"ask",return_value={"task":"original"}):
                planner._refresh(frame,"{}")
            self.assertEqual(planner.version,7)
            with patch.object(q,"ask",side_effect=[{"task":"original"},{"task":"new"}]):
                planner._refresh(frame,'{"recent":[{"idle":true},{"idle":true}]}')
            self.assertEqual((planner.version,planner.task),(8,"new"))

    def test_bad_key_retry(self):
        with patch.object(q,"_request_json",side_effect=[{"":"Minecraft"},{"game":"Minecraft","query":"wood","same":False}]) as ask:
            self.assertEqual(q.ask("启动目标 Minecraft","unused")["game"],"Minecraft")
            self.assertEqual(ask.call_count,2)

    def test_stale_task_not_reused_in_sync(self):
        planner=q.Planner({"id":"mc","name":"Minecraft"},{"id":"mlx:lumine2"},"wood")
        planner.enabled=True
        planner.profile={"game":"Minecraft","system":"rules"}
        planner.task="old"
        with patch.object(q,"ask",return_value={"task":"pickup"}) as ask:
            self.assertIn("pickup",planner.update("frame","logs=42",sync=True))
            self.assertIn("logs=42",ask.call_args.args[0])

    def test_no_injected_input(self):
        ctrl=Mock()
        ctrl._request.return_value={"type":"inputResult","idle":True}
        self.assertEqual(mc.Controller.apply(ctrl,{}),[])
        ctrl._request.assert_called_once_with({"type":"input","action":{"keys_33ms":[],"mouse":{}}},timeout=12)

    def test_unchanged_slices(self):
        ctrl=Mock()
        ctrl._request.return_value={"type":"inputResult","idle":False}
        a={"mouse":{"dx":3},"keys_33ms":[["W"],[],["LB"]]}
        mc.Controller.apply(ctrl,a)
        self.assertEqual(ctrl._request.call_args.args[0]["action"],a)

    def test_only_host_can_select_a_gather_target(self):
        ctrl=Mock()
        ctrl._request.return_value={"type":"inputResult","idle":False}
        keys=[["LB"]]*6
        action=dict(keys_33ms=keys,continuous=True,gather=dict(index=7,name="dirt"))
        mc.Controller.apply(ctrl,action)
        self.assertEqual(ctrl._request.call_args.args[0],dict(type="input",action=dict(keys_33ms=keys,mouse={})))
        mc.Controller.apply(ctrl,action,gather=dict(kind="gather",index=3,name="oak_log"))
        self.assertEqual(ctrl._request.call_args.args[0],dict(type="input",action=dict(keys_33ms=keys,mouse={}),
                                                              gather=dict(index=3,name="oak_log")))

    def test_noop_is_not_key(self):
        row=dp._base_row(0,"frame",{},{"keys_33ms":[[]]*6})
        row["commands"]=[{"source":"idle-assist"}]
        self.assertEqual(dp._base_summary("r",{"name":"mc"},{"id":"mlx"},Mock(steps=1),[row])["withKeys"],0)
