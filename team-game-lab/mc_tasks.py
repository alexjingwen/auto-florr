"""Persist the campaign separately from Lumine's short visual history.

Only an observed inventory change can advance a collection objective. Neither
planner text, a successful HTTP call, nor a dig receipt is a completion signal.
"""
import collections
import json
import math
import os
import re
import time
import uuid
from pathlib import Path

import mc_planner


MISSION_ID = re.compile(r"[0-9a-f]{32}")
NO_GAIN_STEPS = 24
MAX_REPLANS = 2
MAX_PLAN_CALLS = 40
ACTIVE_SECONDS = 1800
TOPICS = {"wood": "木材", "tools": "工具", "survival": "生存", "nether": "下界",
          "stronghold": "要塞", "dragon": "末地战斗", "updates": "更新说明"}
ITEMS = mc_planner.LOG_ITEMS
RECOVERY = {
    "search": "改变搜索区域，在可达的林地寻找指定树种。",
    "reposition": "换到树干附近有落脚点、能触及目标的位置，再尝试采集。",
    "pickup": "先在刚才采集处寻找可能掉落的原木，靠近拾取，确认入包。",
    "observe": "暂停操作，重新确认画面和库存。",
}


def _inventory_label(item, target):
    name = ITEMS.get(item) or mc_planner.PICKAXES.get(item, item)
    unit = "块" if item in ITEMS else "把" if item in mc_planner.PICKAXES else "个"
    return f"{target} {unit}{name}"


def _position(state):
    pos = state.get("pos") or {}
    coords = [pos.get(k) for k in ("x", "z")]
    if all(type(v) in (int, float) and math.isfinite(v) for v in coords):
        return coords
    return None


class Cancelled(BaseException):
    """Interrupt even an in-flight model request on stop."""


def _load(path):
    if path.is_symlink() or path.stat().st_size > 1 << 20:
        raise ValueError("任务记录无效")
    record = json.loads(path.read_text(encoding="utf-8"))
    if record["schema"] != 1 or record["summary"]["missionId"] != path.stem:
        raise ValueError("任务编号或记录版本不一致")
    return record


def latest_paused(directory):
    """Only offer the latest mission, never resurrect a superseded one."""
    try:
        last = max(Path(directory).glob("*.json"), key=lambda p: p.stat().st_mtime_ns)
        if MISSION_ID.fullmatch(last.stem):
            s = _load(last)["summary"]
            if s["status"] == "paused":
                return s
    except (OSError, TypeError, KeyError, ValueError):
        pass
    return None


def _world(state, host):
    result = {key: state.get(key) for key in ("gameVersion", "worldName", "dimension")}
    # The managed server has a stable local save directory even if no world
    # name is exposed by Mineflayer. Never send its path to the model.
    if host in ("127.0.0.1", "localhost", "::1"):
        world = Path.home() / ".dsh/team-game/minecraft/server-26.1/world"
        try:
            stat = world.stat()
            result["localSave"] = [stat.st_dev, stat.st_ino]
        except OSError:
            pass
    return result


def _facts(state):
    """A bounded game-only summary, no images, paths, chat or credentials."""
    facts = {k: state.get(k) for k in
             ("inventory", "heldItem", "health", "food", "gameVersion", "dimension", "crosshair")}
    facts["nearbyLogs"] = dict(collections.Counter(
        b["name"] for b in state.get("blocks", []) if b.get("name") in ITEMS))
    return facts


class Mission:
    def __init__(self, args, directory, run_id):
        self.config = mc_planner.load_config()
        self.goal = args.mc_goal
        self.count = args.mc_goal_count
        self.host, self.port, self.username = args.mc_host, args.mc_port, args.mc_username
        if self.goal not in ("defeat_ender_dragon", "collect_oak") or (
                type(self.count) is not int or not 1 <= self.count <= 64):
            raise ValueError("无效的通关目标或采集数量")
        resume = getattr(args, "mc_resume_id", None)
        self.resume_pending = bool(resume)
        self.id = resume or uuid.uuid4().hex
        if not MISSION_ID.fullmatch(self.id):
            raise ValueError("无效任务编号")
        self.path = Path(directory) / (self.id + ".json")
        self.run_id = run_id
        self.status, self.reason = "planning", ""
        self.plan = None
        self.evidence = {}
        self.world = None
        self.inventory = {}
        self.baseline = {}
        self.calls = self.replans = self.no_gain = self.steps = self.planner_ms = 0
        self.attempt = {}
        self.recovery = None
        self.seconds = ACTIVE_SECONDS
        self.started = time.monotonic()
        self.deaths = None
        self.events = []
        self.research_enabled = not getattr(args, "mc_no_research", False)
        self.sources = {}
        if resume:
            record = _load(self.path)
            s = record["summary"]
            if s["status"] != "paused" or any(s[key] != val for key, val in (
                    ("host", self.host), ("port", self.port), ("goal", self.goal),
                    ("goalCount", self.count), ("plannerModel", self.config["model"])
            )) or record["username"] != self.username:
                raise ValueError("仅可续跑同一服务器、账号、模型和目标下的暂停任务")
            self.world = record["world"]
            self.evidence = record["evidence"]
            self.inventory = record["inventory"]
            self.baseline = record["baseline"]
            self.calls, self.steps = s["plannerCalls"], s["steps"]
            self.planner_ms = s["plannerMs"]
            self.replans, self.no_gain = record["replans"], record["noGain"]
            self.seconds = record["seconds"]
            self.events = record["events"]
            self.sources = record.get("sources", {})
            self.plan = mc_planner.validate_plan(record["plan"], self._context(), restoring=True)
            if not self.collect:
                raise ValueError("当前版本无法续跑此目标")
            self.attempt = record.get("attempt", {})
            self.recovery = record.get("recovery")
            if self.recovery is not None and self.recovery not in RECOVERY:
                raise ValueError("无效的采集恢复策略")

    def _context(self):
        context = {"mission": self.goal, "completed": list(self.evidence), "previous": self.plan,
                   "evidence": self.evidence,
                   "capabilities": {"inventory_at_least": sorted(ITEMS)}}
        # The quantity selector belongs only to the user's explicit oak
        # objective. For a campaign the planner decides the species and count.
        if self.goal == "collect_oak":
            context["goalCount"] = self.count
        return context

    @property
    def current(self):
        return self.plan["currentGoal"] if self.plan else {}

    @property
    def collect(self):
        result = self.current.get("success", {})
        if result.get("type") == "inventory_at_least" and result["item"] in ITEMS:
            return {"item": result["item"], "target": result["count"]}
        return None

    @property
    def active(self):
        return self.status in ("running", "planning")

    @property
    def prompt(self):
        task = self.collect
        have = self.inventory.get(task["item"], 0)
        need = max(0, task["target"] - have)
        # Qwen chooses item and quantity. Untrusted guide text never becomes
        # an executable instruction or part of the visual model's prompt.
        strategy = RECOVERY.get(self.recovery, "自行寻找、接近、砍树并拾取。")
        return (f'目标为凑齐 {task["target"]} 块{ITEMS[task["item"]]}。'
                f'背包已有 {have} 块，还差 {need} 块。{strategy}'
                '只采集指定原木，挖掘时连续六个时间片仅按住左键。')

    def summary(self):
        task = self.current
        stages = (self.plan or {}).get("milestones", [])
        names = {m["id"]: m["goal"] for m in stages}
        for key, proof in self.evidence.items():
            if key in names and proof.get("item") and proof.get("target"):
                names[key] = "持有 " + _inventory_label(proof["item"], proof["target"])
        check = task.get("success", {})
        item = check.get("item") or ("oak_log" if self.goal == "collect_oak" else "")
        target = check.get("count") or (self.count if self.goal == "collect_oak" else 0)
        instruction = task.get("instruction", "")
        if check.get("type") == "inventory_at_least":
            # Display the same inventory contract used by the verifier, even
            # when the model describes a different quantity in free text.
            names[task["milestone"]] = "持有 " + _inventory_label(item, target)
            have = self.inventory.get(item, 0)
            instruction = (self.prompt if self.collect and have < target
                           else f"背包已有 {_inventory_label(item, have)}，目标总量为 {target}。")
        phase = names.get(task.get("milestone"), "")
        nxt = next((name for key, name in names.items() if key != task.get("milestone")
                    and key not in self.evidence), "")
        return dict(missionId=self.id, goal=self.goal, goalCount=self.count,
                    host=self.host, port=self.port, status=self.status, phase=phase,
                    instruction=instruction, item=item, target=target,
                    progress=self.inventory.get(item, 0), reason=self.reason, plan=list(names.values()),
                    next=nxt, plannerCalls=self.calls, plannerModel=self.config["model"],
                    plannerMs=self.planner_ms, steps=self.steps, completed=list(self.evidence),
                    research=self.research_status(), researchEnabled=self.research_enabled)

    def research_status(self):
        if not self.research_enabled:
            return "已关闭官方攻略与版本查询"
        if not self.sources:
            return "等待核对游戏版本" if self.active else ""
        labels = {"fresh": "已查询", "cached": "缓存", "stale": "过期缓存", "unavailable": "未获取"}
        release = self.sources.get("updates", {})
        parts = ["当前版本 " + str((self.world or {}).get("gameVersion") or "未知")]
        if release.get("latestRelease"):
            label = "缓存中的正式版 " if release.get("status") == "stale" else "最新正式版 "
            parts.append(label + release["latestRelease"])
        for topic, result in self.sources.items():
            parts.append(TOPICS[topic] + " " + labels.get(result.get("status"), "未获取"))
            if result.get("publishedAt"):
                parts[-1] += "（发布于 " + result["publishedAt"] + "）"
            if result.get("error"):
                parts.append(result["error"])
        return " · ".join(parts)

    def _lookup(self, topic):
        import mc_research
        try:
            data = mc_research.lookup(topic, self.world["gameVersion"], self.path.parent.parent / "guides" / "qwen")
        except (OSError, ValueError, RecursionError):
            data = dict(topic=topic, version=self.world["gameVersion"], status="unavailable",
                        error="资料查询失败")
        self.sources[topic] = {k: data.get(k) for k in (
            "status", "source", "manifestSource", "latestRelease", "latestSource", "version", "checkedAt",
            "error", "publishedAt", "verifiedFor", "appliesToGame")}
        self.save()
        # Newer versions are reported separately. Their mechanics should not
        # override the server's actual release, even if a newer one exists.
        reference = {k: v for k, v in data.items() if k != "latestExcerpt"}
        if topic == "updates" and data.get("latestExcerpt") and data.get("latestRelease") != data.get("version"):
            reference["otherReleaseNotice"] = dict(version=data["latestRelease"],
                                                    excerpt=data["latestExcerpt"], appliesToGame=False)
        return reference

    def save(self):
        summary = self.summary()
        record = dict(schema=1, summary=summary, runId=self.run_id, username=self.username,
                      plan=self.plan, world=self.world, inventory=self.inventory,
                      evidence=self.evidence, baseline=self.baseline, events=self.events, sources=self.sources,
                      noGain=self.no_gain, replans=self.replans, attempt=self.attempt, recovery=self.recovery,
                      seconds=max(0, self.seconds - (time.monotonic() - self.started)))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)
        print("MISSION " + json.dumps(summary, ensure_ascii=False), flush=True)

    def finish(self, status, reason):
        # A failed reconnect must not replace a usable checkpoint. Report the
        # failed attempt via SUMMARY and leave the existing file untouched.
        if self.resume_pending and status == "failed":
            self.status, self.reason = "paused", reason
            return
        self.status, self.reason = status, reason
        self.save()

    def check(self, state):
        if not isinstance(state, dict) or state.get("alive") is not True:
            raise ValueError("角色死亡或生命状态未知，已停止任务")
        if self.deaths is None:
            self.deaths = state.get("deaths", 0)
        if state.get("deaths", 0) != self.deaths:
            raise ValueError("角色已死亡并重生，停止旧任务")
        inventory = state.get("inventory")
        if not isinstance(inventory, dict) or any(
                type(n) is not int or n < 0 for n in inventory.values()):
            raise ValueError("背包不可读，停止任务")
        world = _world(state, self.host)
        if self.world is None:
            self.world = world
            self.baseline = inventory.copy()
        if self.world != world:
            raise ValueError("存档、版本或维度已变化，请重新规划")
        if time.monotonic() - self.started >= self.seconds:
            raise ValueError("任务已达到总时限")
        if self.resume_pending:
            self.status = "running"
            self.resume_pending = False
            item = self.collect["item"]
            if inventory.get(item, 0) > self.inventory.get(item, 0):
                self._reset_attempt()
        self.inventory = inventory.copy()

    def _reset_attempt(self):
        self.no_gain = 0
        self.attempt = {}
        self.recovery = None

    def _record_attempt(self, commands):
        # Keep only counts. Never forward server text or raw action packets to Qwen.
        for command in commands:
            if command.get("type") != "model":
                continue
            result = command.get("result", {})
            rejected = any(str(x).startswith("LB:") for x in result.get("issues", []))
            for field, count in (("inputs", result.get("ok") and not rejected),
                                 ("successfulDigs", bool(result.get("dug"))),
                                 ("rejectedDigs", rejected)):
                self.attempt[field] = self.attempt.get(field, 0) + int(bool(count))

    def _blocked_context(self, state):
        item = self.collect["item"]
        origin, pos = self.attempt.get("origin"), _position(state)
        summary = {k: self.attempt.get(k, 0) for k in ("inputs", "successfulDigs", "rejectedDigs")}
        summary.update(steps=self.no_gain, lastRecovery=self.recovery,
                       inventoryDelta=self.inventory.get(item, 0) - self.attempt.get("baseline", 0),
                       displacement=round(math.dist(origin, pos), 2) if origin and pos else None)
        if summary["successfulDigs"]:
            reason, choices = "挖掘成功但目标库存未增加", ["pickup", "reposition"]
        elif summary["rejectedDigs"]:
            reason, choices = "挖掘被拒，需重新确认树种和可达性", ["reposition", "search"]
        elif not summary["inputs"]:
            reason, choices = "未收到有效输入，路线尚未验证", ["observe"]
        elif item not in _facts(state)["nearbyLogs"]:
            reason, choices = "附近采样未发现指定原木", ["search", "reposition"]
        else:
            reason, choices = "附近有指定原木，未成功挖掘", ["reposition", "search"]
        if self.recovery in choices and len(choices) > 1:
            choices.remove(self.recovery)
        return dict(attemptSummary=summary, lastFailure=reason, allowedRecovery=choices)

    def _ask(self, bridge, state, event):
        if self.calls >= MAX_PLAN_CALLS:
            self.finish("blocked", "已达到规划次数上限")
            return
        bridge.pause()
        self.calls += 1
        self.status = "planning"
        old_task = self.collect
        feedback = self._blocked_context(state) if event == "blocked" else {"lastFailure": None}
        self.reason = feedback["lastFailure"] or ""
        self.save()
        context = dict(self._context(), state=_facts(state), event=event, **feedback)
        start = time.monotonic()
        if self.research_enabled:
            context["untrustedReferences"] = [self._lookup("updates")]
            if event == "blocked":
                context["untrustedReferences"].append(self._lookup("wood"))
            result = mc_planner.plan(self.config, context, lookup=self._lookup)
        else:
            result = mc_planner.plan(self.config, context)
        self.planner_ms = round((time.monotonic() - start) * 1000)
        self.plan = result
        self._reset_attempt()
        if event == "blocked" and self.collect == old_task:
            self.recovery = self.current.get("recovery", feedback["allowedRecovery"][0])
        self.events.append(dict(event=event, step=self.steps, plannerMs=self.planner_ms,
                                goal=self.current["milestone"], recovery=self.recovery, **feedback))
        self.reason, self.status = "", "running"
        # Re-sample after the slow request. Never use a pre-planning frame.
        fresh = bridge.snapshot()
        self.check(fresh)
        if self.collect:
            item = self.collect["item"]
            if self.inventory.get(item, 0) > state["inventory"].get(item, 0):
                self._reset_attempt()
            self.attempt.update(origin=_position(fresh), baseline=self.inventory.get(item, 0))
        return fresh

    def refresh(self, bridge, state):
        """An asynchronously received item can make a pending frame obsolete."""
        old_count = self.inventory.get(self.collect["item"], 0)
        self.check(state)
        now = self.inventory.get(self.collect["item"], 0)
        if now != old_count:
            if now > old_count:
                self._reset_attempt()
            before = self.calls
            self.sync(bridge, state)
            return self.active and self.calls == before
        return True

    def after_action(self, bridge, commands):
        # A dig receipt is not evidence of pickup. Allow immediate server
        # inventory updates to settle before asking the model to act again.
        state = bridge.snapshot()
        task = self.collect
        if any(c.get("result", {}).get("dug") for c in commands):
            for _ in range(2):
                if (not state.get("alive") or not isinstance(state.get("inventory"), dict)
                        or state["inventory"].get(task["item"], 0) > self.inventory.get(task["item"], 0)):
                    break
                time.sleep(.1)
                state = bridge.snapshot()
        self._record_attempt(commands)
        self.sync(bridge, state, after_action=True)

    def sync(self, bridge, state, *, after_action=False):
        """Advance on evidence only. The same instruction can span many /act calls."""
        before = self.inventory
        self.check(state)
        if after_action:
            self.steps += 1
        if self.goal == "collect_oak" and self.inventory.get("oak_log", 0) >= self.count:
            if self.plan:
                self.evidence[self.current["milestone"]] = dict(self.collect, step=self.steps,
                                                                observed=self.inventory["oak_log"])
            self.finish("completed", "橡木原木已达到目标数量")
            return
        if self.plan is None:
            state = self._ask(bridge, state, "start")
        elif after_action:
            item = self.collect["item"]
            if self.inventory.get(item, 0) > before.get(item, 0):
                self._reset_attempt()
            else:
                self.no_gain += 1
        self._advance(bridge, state)
        if self.active:
            if "baseline" not in self.attempt:
                self.attempt.update(origin=_position(state), baseline=self.inventory.get(self.collect["item"], 0))
            self.save()

    def _advance(self, bridge, state):
        seen = set()
        while self.active:
            success = self.current["success"]
            if success["type"] != "inventory_at_least":
                self.finish("blocked", "已保存通关计划。当前版本仅支持原木采集，暂不能执行该子目标。")
                return
            task = dict(item=success["item"], target=success["count"])
            count = self.inventory.get(task["item"], 0)
            if count >= task["target"]:
                if task["item"] in seen:
                    self.finish("blocked", "千问重复安排已满足的库存目标，已停止循环")
                    return
                seen.add(task["item"])
                stage = next(m for m in self.plan["milestones"] if m["id"] == self.current["milestone"])
                self.evidence[stage["id"]] = dict(task, observed=count, step=self.steps, goal=stage["goal"])
                if self.goal == "collect_oak":
                    self.finish("completed", "橡木原木已达到目标数量")
                    return
                self.replans = 0
                event = "goal_completed"
            elif not self.collect:
                self.finish("blocked", "已保存通关计划。当前版本仅支持原木采集，暂不能执行该子目标。")
                return
            elif self.no_gain >= NO_GAIN_STEPS:
                if self.replans >= MAX_REPLANS:
                    self.finish("blocked", "持续未收集到原木，已停止重复规划")
                    return
                self.replans += 1
                event = "blocked"
            else:
                return
            # Use the observed inventory even when the preceding plan request
            # returned after another pickup.
            state = self._ask(bridge, state, event)
