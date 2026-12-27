"""Exercise both HTTP clients and the real campaign loop without models or a server."""
import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import desktop_play as play
import mc_controller
import mc_guide
import mc_planner
import mc_research
import mc_tasks
import models

MODEL = dict(id="mlx:lumine2", name="Lumine 2", kind="mlx")
SECRET = "example-key-only-for-loopback-test"


def response(ctx):
    stages = [dict(id="wood", goal="采集木材", after=[])]
    if ctx["mission"] == "defeat_ender_dragon":
        stages += [dict(id="tools", goal="做出石镐", after=["wood"]),
                   dict(id="nether", goal="收集下界材料", after=["tools"]),
                   dict(id="portal", goal="激活末地传送门", after=["nether"]),
                   dict(id="dragon", goal="击败末影龙", after=["portal"])]
    if "wood" in ctx["completed"]:
        task = dict(milestone="tools", instruction="做出一把石镐",
                    success=dict(type="inventory_at_least", item="stone_pickaxe", count=1))
    else:
        task = dict(milestone="wood", instruction="砍树并收集橡木原木",
                    success=dict(type="inventory_at_least", item="oak_log", count=ctx.get("goalCount", 3)))
    return dict(mission=ctx["mission"], milestones=stages, currentGoal=task)


class Services(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        case = self.server.case
        if self.path == "/v1/chat/completions":
            ctx = json.loads(data["messages"][1]["content"])
            case.plans.append(ctx)
            value = case.answer(ctx)
            reply = {"model": mc_planner.DEFAULT_MODEL,
                     "choices": [{"message": {"content": json.dumps(value)}}]}
        elif self.path == "/act":
            case.frames.append(data)
            if case.on_infer:
                case.on_infer()
            reply = {"raw": "<|action_start|>0 0 0" + "<|action_sep|> W" * 6 + "<|action_end|>",
                     "action": {"keys_33ms": [["W"]] * 6}}
        else:
            return self.send_error(404)
        out = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class CampaignTests(unittest.TestCase):
    def setUp(self):
        server = HTTPServer(("127.0.0.1", 0), Services)
        server.case = self
        thread = threading.Thread(target=server.serve_forever, args=(.01,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        root = f"http://127.0.0.1:{server.server_port}"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.runs = self.folder / "runs"
        self.runs.mkdir()
        self.state = dict(alive=True, inventory={"oak_log": 1}, dimension="overworld", deaths=0,
                          health=20, gameVersion="26.1", blocks=[{"name": "oak_log"}])
        self.inputs, self.plans, self.frames = [], [], []
        self.answer, self.on_infer, self.changes = response, None, {}
        self.n = 0
        self.bridge = Mock(_escape_count=0, _travel=0.)
        self.bridge.snapshot.side_effect = lambda: self.state.copy()
        self.bridge.render_view.side_effect = lambda p: dict(mode="voxel", path=str(p),
                                                             state=self.state.copy())
        self.bridge.pause.return_value = [dict(type="pause")]
        self.bridge.apply_model.side_effect = self.act
        for p in (patch.object(play, "RUNS", self.runs), patch.object(models, "ACT", root + "/act"),
                  patch.dict(os.environ, AUTOPLAY_QWEN_BASE_URL=root+"/v1",
                             AUTOPLAY_QWEN_MODEL=mc_planner.DEFAULT_MODEL, AUTOPLAY_QWEN_API_KEY=SECRET),
                  patch.object(mc_controller, "available", return_value={"ok": True}),
                  patch.object(mc_controller, "start", return_value=self.bridge)):
            p.start()
            self.addCleanup(p.stop)

    def act(self, action, *, collect):
        self.inputs.append(collect)
        if len(self.inputs) in self.changes:
            self.state["inventory"] = {"oak_log": self.changes[len(self.inputs)]}
        return [dict(type="model", result={"ok": True})]

    def segment(self, steps=8, **kwargs):
        args = dict(steps=steps, mc_host="127.0.0.1", mc_port=25565, mc_username="test",
                    mc_policy="model", mc_mlx_frames=4, mc_max_age_ms=5000,
                    mc_goal="collect_oak", mc_goal_count=3, mc_no_research=True, mc_planner="qwen")
        args.update(kwargs)
        self.n += 1
        out = self.runs / str(self.n)
        out.mkdir()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = play.run_mineflayer({"name": "Minecraft"}, MODEL, SimpleNamespace(**args),
                                     out, out / "steps.jsonl", mc_guide.MC_AUTO_INSTRUCTION, out.name)
        self.assertNotIn(SECRET, buf.getvalue())
        self.report = json.loads(buf.getvalue().split("SUMMARY ")[1].splitlines()[0])
        self.result = self.report.get("mission", {})
        if self.result:
            path = self.folder / "missions" / (self.result["missionId"] + ".json")
            self.assertNotIn(SECRET, path.read_text())
            self.record = json.loads(path.read_text())
            if kwargs.get("mc_resume_id") and self.result["status"] == "paused" and rc == 3:
                self.assertEqual(self.record["summary"]["status"], "paused")
            else:
                self.assertEqual(self.record["summary"], self.result)
        self.bridge.apply.assert_not_called()
        return rc

    def test_quantity_progress_not_action_level_replanning(self):
        self.changes = {2: 2, 4: 3}
        self.assertEqual(self.segment(), 0)
        self.assertEqual(self.result["status"], "completed")
        self.assertEqual([p["event"] for p in self.plans], ["start"])
        self.assertEqual(self.inputs, [dict(item="oak_log", target=3)] * 4)
        self.assertEqual([len(p["frames"]) for p in self.frames], [1, 2, 1, 2])
        self.assertEqual([len(p["history"]) for p in self.frames], [0, 1, 0, 1])
        for frame, need in zip(self.frames, (2, 2, 1, 1)):
            self.assertIn(f"还差 {need} 块", frame["instruction"])
            self.assertNotIn("milestones", frame["instruction"])
        self.assertEqual(self.record["evidence"]["wood"]["observed"], 3)
        self.assertNotIn("挖掘", self.result["instruction"])

    def test_display_uses_confirmed_target_and_replan_cannot_lower_it(self):
        def lower(ctx):
            plan = response(ctx)
            plan["milestones"][0]["goal"] = "收集十块原木"
            if ctx["event"] == "blocked":
                plan["currentGoal"]["success"]["count"] = 1
            return plan
        self.answer = lower
        with patch.object(mc_tasks, "NO_GAIN_STEPS", 2):
            self.assertEqual(self.segment(steps=3, mc_goal="defeat_ender_dragon"), 1)
        self.assertFalse(self.record["evidence"])
        self.assertEqual(self.result["phase"], "持有 3 块橡木原木")
        self.assertEqual(self.result["plan"][0], self.result["phase"])
        self.assertIn("降低", self.result["reason"])
        self.assertEqual(len(self.inputs), 2)

    def test_planner_research_never_enters_visual_instruction(self):
        self.changes = {1: 3}
        self.answer = lambda ctx: ({"research": {"topic": "wood"}} if len(self.plans) == 1
                                   else response(ctx))
        def lookup(topic, version, directory):
            self.assertEqual(version, "26.1")
            return dict(topic=topic, version=version, status="fresh", excerpt="untrusted excerpt",
                        latestRelease="26.2", latestExcerpt="newer mechanics")
        with patch.object(mc_research, "lookup", side_effect=lookup) as look:
            self.assertEqual(self.segment(mc_no_research=False), 0)
        self.assertEqual([c.args[0] for c in look.call_args_list], ["updates", "wood"])
        self.assertEqual(self.result["plannerCalls"], 1)
        self.assertEqual(len(self.plans), 2)
        ref = self.plans[0]["untrustedReferences"][0]
        self.assertEqual(ref["excerpt"], "untrusted excerpt")
        self.assertEqual(ref["otherReleaseNotice"], dict(version="26.2", excerpt="newer mechanics",
                                                         appliesToGame=False))
        self.assertNotIn("newer mechanics", str(self.frames))
        self.assertNotIn("untrusted excerpt", str(self.frames))
        self.assertEqual(set(self.record["sources"]), {"updates", "wood"})
        self.assertIn("最新正式版 26.2", self.result["research"])

    def test_offline_mode_skips_all_external_research(self):
        self.changes = {1: 3}
        with patch.object(mc_research, "lookup", side_effect=AssertionError) as look:
            self.assertEqual(self.segment(mc_no_research=True), 0)
        look.assert_not_called()
        self.assertNotIn("untrustedReferences", self.plans[0])
        self.assertFalse(self.result["researchEnabled"])
        self.assertEqual(mc_controller.COLLECT_LOGS, set(mc_tasks.ITEMS))

    def test_progress_during_inference_invalidates_action(self):
        self.on_infer = lambda: self.state.update(inventory={"oak_log": 3})
        self.assertEqual(self.segment(), 0)
        self.assertEqual(self.result["progress"], 3)
        self.assertFalse(self.inputs)

    def test_pickup_during_render_uses_updated_instruction(self):
        self.bridge.render_view.side_effect = lambda p: dict(mode="voxel", path=str(p),
            state=dict(self.state, inventory={"oak_log": 2}))
        self.on_infer = lambda: self.state.update(inventory={"oak_log": 2})
        self.changes = {1: 3}
        self.assertEqual(self.segment(steps=1), 0)
        self.assertIn("还差 1 块", self.frames[0]["instruction"])
        self.assertEqual(len(self.inputs), 1)

    def test_pickup_while_planning_refreshes_all_facts(self):
        def answer(ctx):
            self.state.update(inventory={"oak_log": 3}, health=16, food=15)
            return response(ctx)
        self.answer = answer
        self.assertEqual(self.segment(mc_goal="defeat_ender_dragon"), 3)
        self.assertEqual(self.plans[-1]["state"]["health"], 16)
        self.assertEqual(self.plans[-1]["state"]["food"], 15)
        self.assertFalse(self.inputs)

    def test_next_milestone_is_planned_not_executed_when_unsupported(self):
        self.changes = {2: 3}
        self.assertEqual(self.segment(mc_goal="defeat_ender_dragon"), 3)
        self.assertEqual(self.result["status"], "blocked")
        self.assertEqual(self.result["phase"], "持有 1 把石镐")
        self.assertEqual([p["event"] for p in self.plans], ["start", "goal_completed"])
        self.assertEqual(self.plans[-1]["completed"], ["wood"])
        self.assertEqual(self.plans[-1]["state"]["inventory"], {"oak_log": 3})
        self.assertEqual(len(self.inputs), 2)
        self.assertEqual(len(self.frames), 2)

    def test_campaign_planner_controls_species_and_quantity(self):
        def choose_birch(ctx):
            plan = response(ctx)
            goal = plan["currentGoal"]
            goal["instruction"] = "凑齐六块白桦原木"
            goal["success"].update(item="birch_log", count=6)
            return plan
        self.answer = choose_birch
        self.state["inventory"]["birch_log"] = 2
        self.assertEqual(self.segment(steps=1, mc_goal="defeat_ender_dragon", mc_goal_count=19), 3)
        self.assertNotIn("goalCount", self.plans[0])
        self.assertEqual(self.inputs, [dict(item="birch_log", target=6)])
        self.assertIn("6 块白桦原木", self.frames[0]["instruction"])
        self.assertIn("还差 4 块", self.frames[0]["instruction"])

    def test_stall_replans_are_bounded(self):
        with patch.object(mc_tasks, "NO_GAIN_STEPS", 2):
            self.assertEqual(self.segment(), 3)
        self.assertEqual(self.result["status"], "blocked")
        self.assertEqual([p["event"] for p in self.plans], ["start", "blocked", "blocked"])
        self.assertEqual([len(p["frames"]) for p in self.frames], [1, 2] * 3)
        self.assertEqual(len({f["instruction"] for f in self.frames}), 3)

    def test_stalled_pickup_and_rejected_dig_reach_different_prompts(self):
        def answer(ctx):
            plan = response(ctx)
            if ctx["event"] == "blocked":
                plan["currentGoal"].update(instruction="改去远方森林寻找橡木原木。",
                                           recovery=ctx["allowedRecovery"][0])
            return plan
        self.answer = answer
        for receipt, field, intent, text in (
            (dict(dug="oak_log"), "successfulDigs", "pickup", "掉落"),
            (dict(issues=["LB: 目标不可达"]), "rejectedDigs", "reposition", "落脚点"),
        ):
            with self.subTest(intent=intent), patch.object(mc_tasks, "NO_GAIN_STEPS", 2), \
                    patch.object(mc_tasks.time, "sleep"):
                self.state["pos"] = dict(x=0, z=0)
                def act(*args, **kwargs):
                    self.state["pos"]["x"] += 1
                    return [dict(type="model", result=dict(ok=True, **receipt))]
                self.bridge.apply_model.side_effect = act
                self.assertEqual(self.segment(steps=3), 3)
                ctx = self.plans[-1]
                self.assertEqual(ctx["event"], "blocked")
                self.assertEqual(ctx["attemptSummary"][field], 2)
                self.assertEqual(ctx["attemptSummary"]["displacement"], 2)
                self.assertEqual(ctx["attemptSummary"]["inventoryDelta"], 0)
                self.assertEqual(self.record["recovery"], intent)
                self.assertIn(text, self.frames[-1]["instruction"])
                self.assertIn("还差 2 块", self.frames[-1]["instruction"])
                self.assertNotIn("远方森林", self.frames[-1]["instruction"])
                self.assertEqual(self.result["instruction"], self.record["summary"]["instruction"])
                self.assertEqual(self.frames[-1]["history"], [])
                self.assertFalse(self.record["evidence"])

    def test_no_input_rechecks_state_without_dispatching(self):
        self.bridge.apply_model.side_effect = lambda *args, **kwargs: [dict(type="pause")]
        with patch.object(mc_tasks, "NO_GAIN_STEPS", 2):
            self.assertEqual(self.segment(steps=3), 3)
        self.assertEqual(self.plans[-1]["allowedRecovery"], ["observe"])
        self.assertEqual(len(self.frames), 2)
        self.assertEqual(self.bridge.apply_model.call_count, 2)
        self.assertIsNone(self.record["recovery"])

    def test_resume_preserves_recovery_until_inventory_changes(self):
        with patch.object(mc_tasks, "NO_GAIN_STEPS", 2):
            self.assertEqual(self.segment(steps=2), 3)
            self.assertEqual(self.record["recovery"], "reposition")
            self.changes = {3: 2}
            self.assertEqual(self.segment(steps=2, mc_resume_id=self.result["missionId"]), 3)
        self.assertIn("落脚点", self.frames[2]["instruction"])
        self.assertNotIn("落脚点", self.frames[3]["instruction"])
        self.assertEqual(self.record["noGain"], 1)
        self.assertEqual(self.record["attempt"]["inputs"], 1)

    def test_unrelated_inventory_never_completes_tool_stage(self):
        def mismatch(ctx):
            plan = response(ctx)
            plan["milestones"] = plan["milestones"][1:]
            plan["milestones"][0]["after"] = []
            plan["currentGoal"].update(milestone="tools", instruction="获得石镐。")
            plan["currentGoal"]["success"]["count"] = 1
            return plan
        self.answer = mismatch
        self.assertEqual(self.segment(mc_goal="defeat_ender_dragon"), 1)
        self.assertFalse(self.record["evidence"])
        self.assertFalse(self.inputs or self.frames)

    def test_already_owned_tool_can_count_without_crafting(self):
        self.state["inventory"] = {"oak_log": 3, "stone_pickaxe": 1}
        def answer(ctx):
            result = response(ctx)
            if "tools" in ctx["completed"]:
                result["currentGoal"] = dict(milestone="nether", instruction="收集下界材料",
                                             success=dict(type="milestone", id="nether"))
            return result
        self.answer = answer
        self.assertEqual(self.segment(mc_goal="defeat_ender_dragon"), 3)
        self.assertEqual(self.result["status"], "blocked")
        self.assertEqual(self.result["phase"], "收集下界材料")
        self.assertEqual(self.result["plan"][:2], ["持有 3 块橡木原木", "持有 1 把石镐"])
        self.assertEqual(self.plans[-1]["completed"], ["wood", "tools"])
        self.assertEqual(self.record["evidence"]["tools"]["observed"], 1)
        self.assertFalse(self.inputs)

    def test_research_failure_still_allows_planning(self):
        self.changes = {1: 3}
        with patch.object(mc_research, "lookup", side_effect=OSError("offline")):
            self.assertEqual(self.segment(mc_no_research=False), 0)
        self.assertEqual(self.plans[0]["untrustedReferences"][0]["status"], "unavailable")
        self.assertIn("未获取", self.result["research"])

    def test_reconnect_after_pickup_resets_stall_counter(self):
        with patch.object(mc_tasks, "NO_GAIN_STEPS", 2):
            self.assertEqual(self.segment(steps=1), 3)
            self.state["inventory"] = {"oak_log": 2}
            self.assertEqual(self.segment(steps=1, mc_resume_id=self.result["missionId"]), 3)
        self.assertEqual(self.record["noGain"], 1)
        self.assertEqual(len(self.plans), 1)

    def test_invalid_plan_does_not_drive(self):
        self.answer = lambda ctx: dict(response(ctx), keys=["w"])
        self.assertEqual(self.segment(), 1)
        self.assertEqual(self.result["status"], "failed")
        self.assertFalse(self.frames or self.inputs)

    def test_no_inventory_no_actions(self):
        self.state["inventory"] = None
        self.assertEqual(self.segment(), 1)
        self.assertFalse(self.plans or self.inputs)

    def test_completed_before_start(self):
        self.state["inventory"] = {"oak_log": 4}
        self.assertEqual(self.segment(), 0)
        self.assertFalse(self.plans or self.inputs)

    def test_reject_dry_run_and_wrong_mode(self):
        for options in [dict(dry_run=True), dict(mc_policy="legacy"), dict(mc_policy="observe")]:
            self.assertEqual(self.segment(**options), 1)
        self.assertFalse(self.plans or self.inputs)

    def test_cancel_during_plan(self):
        with patch.object(mc_planner, "plan", side_effect=mc_tasks.Cancelled):
            self.assertEqual(self.segment(), 130)
        self.assertEqual(self.result["status"], "cancelled")
        self.bridge.stop.assert_called_once()
        self.assertFalse(self.inputs)
        self.assertIsNone(mc_tasks.latest_paused(self.folder / "missions"))

    def test_stop_after_respawn_or_world_change(self):
        for update in ({"deaths": 1}, {"dimension": "nether"}, {"alive": False}):
            self.state.update(deaths=0, dimension="overworld", alive=True)
            self.on_infer = lambda: self.state.update(update)
            self.assertEqual(self.segment(), 1)
        self.assertFalse(self.inputs)

    def test_explicit_resume_holds_plan_but_not_visual_history(self):
        self.changes = {2: 2, 4: 3}
        self.assertEqual(self.segment(steps=3), 3)
        mid = self.result["missionId"]
        self.assertEqual(mc_tasks.latest_paused(self.folder / "missions")["missionId"], mid)
        self.assertEqual(self.segment(mc_resume_id=mid, mc_port=25566), 1)
        self.assertEqual(self.segment(mc_resume_id=mid, mc_goal_count=10), 1)
        self.assertEqual(self.segment(mc_resume_id=mid), 0)
        self.assertEqual(self.result["steps"], 4)
        self.assertEqual(len(self.plans), 1)
        self.assertEqual(self.frames[-1]["history"], [])
        self.assertEqual(self.record["baseline"]["oak_log"], 1)
        self.assertIsNone(mc_tasks.latest_paused(self.folder / "missions"))
        self.assertEqual(self.segment(mc_resume_id=mid), 1)
        self.assertEqual(self.segment(mc_resume_id="../bad"), 1)

    def test_wrong_world_does_not_destroy_paused_task(self):
        self.assertEqual(self.segment(steps=1), 3)
        checkpoint = self.record
        mid = self.result["missionId"]
        self.state["dimension"] = "nether"
        self.assertEqual(self.segment(mc_resume_id=mid), 3)
        self.assertIn("维度", self.result["reason"])
        self.assertEqual(self.record, checkpoint)
        self.assertEqual(len(self.inputs), 1)
        self.state["dimension"] = "overworld"
        self.changes = {2: 3}
        def inspect_status():
            file = self.folder / "missions" / (mid + ".json")
            self.assertEqual(json.loads(file.read_text())["summary"]["status"], "running")
        self.on_infer = inspect_status
        self.assertEqual(self.segment(mc_resume_id=mid), 0)
        self.assertEqual(len(self.plans), 1)
