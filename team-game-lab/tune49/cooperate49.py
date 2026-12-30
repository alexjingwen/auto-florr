"""Experimental Qwen → Lumine2 bridge. Never dispatch input from this module."""

from pathlib import Path
import actor_priority
import florr_growth as growth
from strategy49 import decide, command, semantic_options


def verify(plan, before, after):
    """Call only for two observations of the same role in the same session."""
    if (
        not before
        or not after
        or any(before.get(k) != after.get(k) for k in ("scene", "mode"))
    ):
        return "unverified"
    if plan["intent"] == "查看":
        return (
            "confirmed"
            if after.get("panel")
            == {"背包": "inventory", "天赋": "talents", "合成": "craft"}.get(
                plan.get("source"), "unknown-panel"
            )
            else "unverified"
        )
    if plan["intent"] != "拖动" or before.get("panel") != "inventory":
        return "unverified"
    info, _, sources, _ = semantic_options(before)
    slots = info["逐格"]
    if plan["source"] not in sources[1:] or plan["target"] not in slots:
        return "unverified"
    idx = list(slots).index(plan["target"])
    orig = before["main"]
    now = after.get("main", [])
    if (
        len(now) != len(orig)
        or any(t in ("?", None, "") for t in orig + now)
        or orig[idx] == plan["source"]
    ):
        return "unverified"
    changed = [i for i, (a, b) in enumerate(zip(orig, now)) if a != b]
    if not changed:
        return "unchanged"
    if len(changed) != 1:
        return "unverified"
    if changed == [idx] and now[idx] == plan["source"]:
        return "confirmed"
    if changed != [idx] and now[changed[0]] == plan["source"]:
        return "wrong_slot"
    return "unverified"


class CooperativePolicy:
    def __init__(self, visual):
        self.visual = visual

    def review(self, path, history=None, current=None, previous=None):
        reasons = actor_priority.danger("florr", current or {}, previous)
        if reasons:
            return dict(
                local_goal=actor_priority.local_goal(reasons), plan=None, pair=None
            )
        obs = growth.read(Path(path))
        if not obs:
            return dict(plan=None, pair=None)
        evidence = None
        if obs.get("panel") == "talents":
            from talent49 import extract

            evidence = extract(path)
            history = dict(history or {}, nodeEvidence=evidence)
        plan = decide(path, obs, history)
        pair = command(plan)
        if pair and ("无" in pair or not all(pair)):
            pair = None
        return dict(plan=plan, pair=pair, before=obs, evidence=evidence)

    def step(self, frame, start, decision, current=None, previous=None):
        reasons = actor_priority.danger("florr", current or {}, previous)
        if reasons:
            return dict(local_goal=actor_priority.local_goal(reasons), packet=None)
        pair = decision.get("pair")
        if not pair:
            return dict(local_goal=decision.get("local_goal"), packet=None)
        if not set(pair).issubset(self.visual.meta["labels"]):
            return dict(packet=None, status="unseen_label")
        return dict(packet=self.visual.infer(frame, start, *pair))

    def check(self, decision, path):
        if not decision.get("plan"):
            return "unverified"
        return verify(decision["plan"], decision["before"], growth.read(Path(path)))
