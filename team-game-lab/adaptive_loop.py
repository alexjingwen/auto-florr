"""Observation, planning and short action history shared by all game surfaces."""
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from qwen_planner import Planner, mc_view_note


@dataclass
class Decision:
    version: int
    instruction: str
    frames: list
    history: list
    frame_id: str
    observation: dict

    def control_prompt(self):
        obs = self.observation
        held = " ".join(obs.get("held") or []) or "无"
        feedback = ""
        if obs.get("timedOut"):
            feedback = "上次按住已超时释放。"
        elif obs.get("recent") and obs["recent"][-1].get("idle"):
            feedback = "上一轮没有输入，请重新判断当前可执行的操作。"
        elif obs.get("sameFrame") and obs.get("recent"):
            feedback = "前次输入后画面未变。请自主判断是否继续按住、释放或改变操作。"
        task = self.instruction.rpartition("当前目标：")[2] if self.version else self.instruction
        view = mc_view_note(obs.get("view")) if obs.get("surface") == "minecraft" else ""
        return (f"{view}当前目标：{task}\n当前按住：{held}。{feedback}"
                "根据当前画面直接操作，需要等待才保持静止。末片仍按下的键会持续到下次输入，"
                "最长8秒。短按需在本包内松开，下一片省略即松开。")

    def metadata(self):
        return dict(frameId=self.frame_id, contextFrames=len(self.frames),
                    taskVersion=self.version, observation=self.observation,
                    qwenTask=self.instruction.rpartition("当前目标：")[2] or self.instruction)


class AdaptiveLoop:
    def __init__(self, game, model, goal, surface, identity=""):
        self.surface = surface
        self.goal = goal
        view = identity if surface == "minecraft" else f"adaptive:{surface}:{identity}"
        self.planner = Planner(game, model, goal, view)
        self.stalled = 0
        self._view_start = 0

    def observe(self, frame, state, rows):
        frame = str(frame)
        frame_id = hashlib.sha256(Path(frame).read_bytes()).hexdigest()[:16]
        ready = True
        if self.surface == "minecraft":
            view = state.get("view") or "未知视图"
            if self.planner.mc_view != view:
                # Skipped observations do not create rows. Remember the boundary
                # even if the rendering mode switches back while Qwen is busy.
                self._view_start = len(rows)
            ready = self.planner.prepare_mc_view(view)
        recent = [r for r in rows[max(self._view_start, len(rows)-4):] if r.get("frameId")]
        prev = recent[-1] if recent else None
        same = frame_id == prev["frameId"] if prev else None
        stalled = prev and (same or not prev.get("commands") or prev.get("ignored"))
        self.stalled = self.stalled + 1 if stalled else 0
        obs = dict(state, observedAfter=len(rows), surface=self.surface, sameFrame=same, stalled=self.stalled,
                   recentDistinctFrames=len({r["frameId"] for r in recent} | {frame_id}),
                   recent=[dict(input=r.get("modelKeys", []), mouse=r.get("mouse"),
                                idle=not r.get("commands"), ignored=r.get("ignored", []),
                                effect=[c.get("applied", [])[:2] for c in r.get("commands", [])],
                                cursor=r["observation"].get("cursor"),
                                inputState=r.get("inputState"),
                                position=r["observation"].get("pos"),
                                hud=r["observation"].get("hud"), task=r["taskVersion"])
                           for r in recent])
        if not ready:
            return Decision(0, self.planner.goal, [frame], [], frame_id, obs)
        self.planner.update(frame, json.dumps(obs, ensure_ascii=False))
        version, instruction = self.planner.snapshot
        frames, history = [frame], []
        # Only pair real, accepted native actions with the frame that generated them.
        if (prev and self.planner.enabled and prev["taskVersion"] == version
                and prev.get("commands") and not prev.get("ignored") and not same
                and prev.get("parseOk") and prev.get("raw") and prev.get("native", True)):
            frames.insert(0, prev["shot"])
            history.append(prev["raw"])
        if (self.planner.enabled and not obs.get("observeOnly") and "held" not in obs
                and prev and prev.get("native", True) and not prev.get("commands")
                and prev.get("parseOk") and prev["taskVersion"] == version):
            instruction = "上轮没有输入。依据最新画面判断是否仍需等待，若可执行请直接操作。\n" + instruction
        return Decision(version, instruction, frames, history, frame_id, obs)

@dataclass(frozen=True)
class InventoryGoal:
    item: str
    target: int

    @classmethod
    def parse(cls, text):
        import re
        if "[inventory:" not in text:
            return None
        m = re.fullmatch(r"([^\[]*)\[inventory:([a-z0-9_.:-]+)=([1-9][0-9]{0,6})\]\s*", text, re.S)
        if not m:
            raise ValueError("库存目标格式错误 [inventory:item_id=数量]")
        return cls(m[2], int(m[3]))

    def measure(self, state):
        inventory = state.get("inventory")
        if not isinstance(inventory, list):
            raise ValueError("缺少库存快照，暂停验收")
        total = 0
        for name, count in inventory:
            if not isinstance(name, str) or type(count) is not int or count < 0:
                raise ValueError("无效库存快照")
            if name == self.item:
                total += count
        return dict(item=self.item, target=self.target, observed=total,
                    remaining=max(0, self.target-total), complete=total >= self.target)
