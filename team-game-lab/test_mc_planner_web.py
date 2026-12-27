"""WebUI 与千问规划子进程之间的参数、进度和生命周期。无需权重或游戏。"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import console_app as core
import webui_server as web

IDENT = "a" * 32
MODEL = dict(id="mlx:lumine2", kind="mlx", name="Lumine 2", ready=True,
             drive="native", source="MLX", params="9B")
PLAN = dict(mode="mc", mcPolicy="model", mcPlanner="qwen", mcGoal="collect_oak", mcGoalCount=5,
            mcMlxFrames=3, steps=20)
KEY = "AUTOPLAY_QWEN_API_KEY"


def progress(status="running", **kwargs):
    data = dict(missionId=IDENT, status=status, phase="采集木材", instruction="凑齐 5 块橡木原木",
                plan=["采集木材"], goal=PLAN["mcGoal"], goalCount=5, plannerCalls=1,
                progress=2, target=5, host="127.0.0.1", port=25565)
    data.update(kwargs)
    return data


class PlannerWebTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for guard in (patch.object(core, "APP_DIR", Path(tmp.name)),
                      patch.dict(os.environ, AUTOPLAY_QWEN_BASE_URL="http://127.0.0.1:8888/v1",
                                 AUTOPLAY_QWEN_MODEL="mock", AUTOPLAY_QWEN_API_KEY="not-a-real-key"),
                      patch.object(core, "service_health", return_value={"loaded": True})):
            guard.start()
            self.addCleanup(guard.stop)
        self.init_backend()
        run_json = patch.object(core, "run_json", return_value={"ok": True, "status": {}})
        self.run_json = run_json.start()
        self.addCleanup(run_json.stop)

    def init_backend(self):
        with patch.object(core, "run_json", return_value=None), patch.object(web.threading, "Thread"):
            self.ui = web.Backend()
        self.ui.model = MODEL.copy()
        self.ui._compute_health = Mock(return_value={})
        self.ui._record_mc_round = Mock()
        self.ui._run_bg = Mock()

    def pump(self, *messages):
        with patch.object(self.ui.q, "get", side_effect=messages), self.assertRaises(StopIteration):
            self.ui._pump()

    def complete(self, status, rc, **kwargs):
        event = progress(status, **kwargs)
        self.pump(("out", "MISSION " + json.dumps(event)),
                  ("out", "SUMMARY " + json.dumps({"mission": event})), ("rc", rc))

    def test_only_legacy_mc_loops_and_other_policies_remain_explicit(self):
        self.assertFalse(self.ui.start_play(dict(mode="mc", mcPolicy="explore"))["ok"])
        with patch.object(web.mc_planner, "load_config") as config:
            for policy in (None, "legacy", "observe", "model"):
                with self.subTest(policy=policy):
                    payload = {"mode": "mc"}
                    if policy:
                        payload["mcPolicy"] = policy
                    self.assertTrue(self.ui.start_play(payload)["ok"])
                    cmd = self.ui._run_bg.call_args.args[0]
                    self.assertEqual(cmd[cmd.index("--mc-policy") + 1], policy or "legacy")
                    self.assertNotIn("--mc-planner", cmd)
                    self.assertEqual(self.ui.auto_loop, policy in (None, "legacy"))
                    self.assertTrue(self.ui.stop_command()["ok"])
            config.assert_not_called()

    def test_manual_mineflayer_respects_explicit_policy(self):
        self.ui.selected_local = dict(id="minecraft:test", kind="minecraft", name="MC")
        payload = dict(mode="local", controller="mineflayer", mcPolicy="model", mcMlxFrames=3)
        self.assertTrue(self.ui.start_play(payload)["ok"])
        cmd = self.ui._run_bg.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--mc-policy") + 1], "model")
        self.assertEqual(cmd[cmd.index("--mc-mlx-frames") + 1], "3")
        self.assertFalse(self.ui.auto_loop)
        self.assertFalse(self.ui.start_play(dict(payload, mcPolicy="explore"))["ok"])

    def test_ego_results_and_paused_mission_coexist(self):
        self.assertTrue(self.ui.start_play(PLAN)["ok"])
        self.complete("paused", 3)
        self.ui.selected_web = dict(id="dock", name="星港")
        self.ui.web_items = [self.ui.selected_web]
        with patch.object(web.ego_driver, "available", return_value=True):
            self.assertTrue(self.ui.start_play({"mode": "web"})["ok"])
        result = dict(game="dock", steps=8, inputs=6, score=6, stopped="steps")
        self.pump(("out", web.ego_driver.PREFIX + json.dumps(result)), ("rc", 0))
        state = self.ui.state()
        self.assertEqual(state["webResult"], dict(result, name="星港"))
        self.assertEqual(state["mcMission"]["status"], "paused")
        self.assertFalse(state["autoLoop"])

    def test_cancel_during_server_start_preserves_session_cleanup(self):
        def start(script, verb, *args, **kwargs):
            if verb == "start":
                self.assertTrue(self.ui.stop_command()["ok"])
                return dict(ok=True, reused=False, status={"pid": 22})
            return {"ok": True}
        self.run_json.side_effect = start
        self.assertFalse(self.ui.start_play(PLAN)["ok"])
        self.ui._run_bg.assert_not_called()
        self.assertEqual(self.ui.mc_mission["status"], "cancelled")
        self.ui.shutdown_cleanup()
        self.run_json.assert_called_with(core.MC_SERVER, "stop", "--expected-pid", "22", timeout=15)

    def test_args_are_validated_before_start(self):
        for invalid in (dict(mcPlanner="unknown"), dict(mcPolicy="observe"), dict(mode="web"),
                        dict(mcGoalCount=True), dict(mcGoalCount=0), dict(mcGoalCount=65),
                        dict(mcGoalCount="3"), dict(mcGoal="not_supported"), dict(mcResumeId="../a"),
                        dict(mcResearch="false"), dict(mcResearch=1), dict(mcResearch=None),
                        dict(mcResumeId=IDENT), dict(mcPlanner="off")):
            with self.subTest(invalid):
                self.assertFalse(self.ui.start_play(dict(PLAN, **invalid))["ok"])
                self.assertFalse(self.ui.mc_loop)
        self.ui.model["id"] = "mlx:other"
        self.assertFalse(self.ui.start_play(PLAN)["ok"])
        self.run_json.assert_not_called()
        self.ui._run_bg.assert_not_called()

    def test_missing_config_does_not_start_server_or_fallback(self):
        with patch.dict(os.environ, AUTOPLAY_QWEN_BASE_URL=""):
            result = self.ui.start_play(PLAN)
        self.assertFalse(result["ok"])
        self.assertIn("AUTOPLAY_QWEN_BASE_URL", result["error"])
        self.run_json.assert_not_called()
        self.ui._run_bg.assert_not_called()

    def test_argv_and_child_environment(self):
        self.assertTrue(self.ui.start_play(PLAN)["ok"])
        cmd, cwd, generation = self.ui._run_bg.call_args.args
        for key, value in (("--mc-planner", "qwen"), ("--mc-goal", "collect_oak"),
                           ("--mc-goal-count", "5"), ("--mc-mlx-frames", "3"), ("--steps", "20")):
            self.assertEqual(cmd[cmd.index(key) + 1], value)
        for key in ("--instruction", "--allow-control", "--launch", "--mc-resume-id", "--mc-no-research"):
            self.assertNotIn(key, cmd)
        self.assertNotIn("not-a-real-key", core.cmd_display(cmd))
        self.assertNotIn("not-a-real-key", json.dumps(self.ui.state()))
        self.assertNotIn(KEY, core.ENV)
        with patch.object(web.os, "getpgid", return_value=1), patch.object(web.subprocess, "Popen") as pop:
            self.ui._worker(cmd, cwd, generation)
            self.assertEqual(pop.call_args.kwargs["env"][KEY], "not-a-real-key")
            self.ui.proc = None
            self.ui._worker(["python", "other.py"], cwd, generation)
            self.assertNotIn(KEY, pop.call_args.kwargs["env"])
        self.assertNotIn(KEY, core.ENV)

    def test_research_can_be_disabled_and_progress_is_visible(self):
        self.assertTrue(self.ui.start_play(dict(PLAN, mcResearch=False))["ok"])
        cmd = self.ui._run_bg.call_args.args[0]
        self.assertIn("--mc-no-research", cmd)
        self.assertFalse(self.ui.state()["mcMission"]["researchEnabled"])
        self.assertTrue(self.ui._mission_update(progress(research="未联网")))
        self.assertEqual(self.ui.state()["mcMission"]["research"], "未联网")
        self.complete("paused", 3, researchEnabled=False, research="未联网")
        self.assertFalse(self.ui.state()["mcMission"]["researchEnabled"])
        self.assertTrue(self.ui.start_play(dict(PLAN, mcResumeId=IDENT))["ok"])
        self.assertIn("--mc-no-research", self.ui._run_bg.call_args.args[0])
        self.complete("paused", 3, researchEnabled=False, research="未联网")
        self.assertTrue(self.ui.start_play(dict(PLAN, mcResumeId=IDENT, mcResearch=True))["ok"])
        self.assertNotIn("--mc-no-research", self.ui._run_bg.call_args.args[0])
        self.assertTrue(self.ui._mission_update(progress(research="当前 26.1 · 已查木材攻略")))
        self.assertIn("木材攻略", self.ui.state()["mcMission"]["research"])

    def test_live_progress_and_explicit_resume(self):
        self.assertTrue(self.ui.start_play(PLAN)["ok"])
        self.assertFalse(self.ui.auto_loop)
        self.pump(("out", "MISSION " + json.dumps(progress())),
                  ("out", "MISSION " + json.dumps(progress(missionId="b" * 32, progress=99))))
        state = self.ui.state()
        self.assertEqual(state["mcPlanner"], "qwen")
        self.assertEqual(state["mcMission"]["progress"], 2)
        self.assertEqual(state["mcMission"]["plan"], ["采集木材"])
        self.complete("paused", 3)
        self.assertFalse(self.ui.mc_loop)
        self.assertEqual(self.ui.run_status["tone"], "warn")
        resume = dict(PLAN, mcResumeId=IDENT)
        for change in (dict(mcHost="localhost"), dict(mcPort=25566), dict(mcGoalCount=4),
                       dict(mcGoal="defeat_ender_dragon"), dict(mcResumeId="b" * 32)):
            self.assertFalse(self.ui.start_play(dict(resume, **change))["ok"])
        self.assertTrue(self.ui.start_play(resume)["ok"])
        cmd = self.ui._run_bg.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--mc-resume-id") + 1], IDENT)
        self.complete("completed", 0, progress=5)
        self.assertEqual(self.ui.mc_mission["status"], "completed")
        self.assertEqual(self.ui.run_status["tone"], "good")
        self.assertFalse(self.ui.start_play(resume)["ok"])

    def test_restart_offers_latest_pause_without_auto_start(self):
        path = core.APP_DIR / "missions" / (IDENT + ".json")
        path.parent.mkdir()
        path.write_text(json.dumps(dict(schema=1, summary=progress("paused"))))
        self.init_backend()
        self.assertEqual(self.ui.state()["mcMission"]["missionId"], IDENT)
        self.assertFalse(self.ui.auto_loop)
        self.assertFalse(self.ui.mc_loop)
        self.ui._run_bg.assert_not_called()

    def test_no_false_success_or_auto_resume(self):
        for status, rc, expected in (("blocked", 3, "blocked"), ("completed", 1, "failed"),
                                     ("completed", 0, "failed"), ("running", 0, "failed")):
            self.assertTrue(self.ui.start_play(PLAN)["ok"])
            self.complete(status, rc)
            self.assertFalse(self.ui.mc_loop)
            self.assertFalse(self.ui.auto_loop)
            self.assertEqual(self.ui.mc_mission["status"], expected)
            self.assertNotEqual(self.ui.run_status["tone"], "good")
        self.assertTrue(self.ui.start_play(PLAN)["ok"])
        self.pump(("out", "MISSION " + json.dumps(progress("completed"))), ("rc", 0))
        self.assertEqual(self.ui.mc_mission["status"], "failed")

    def test_stop_discards_late_progress(self):
        self.assertTrue(self.ui.start_play(PLAN)["ok"])
        self.assertTrue(self.ui._mission_update(progress()))
        self.ui.proc = Mock()
        self.ui.proc.poll.return_value = 0
        self.assertTrue(self.ui.stop_command()["ok"])
        self.complete("completed", 0, progress=5)
        self.assertFalse(self.ui.mc_loop)
        self.assertEqual(self.ui.mc_mission["status"], "cancelled")
        self.assertEqual(self.ui.run_status["tone"], "muted")
        self.assertFalse(self.ui.start_play(dict(PLAN, mcResumeId=IDENT))["ok"])


if __name__ == "__main__":
    unittest.main()
