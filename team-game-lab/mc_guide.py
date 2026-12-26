#!/usr/bin/env python3
"""AutoPlay 攻略官产出的策略配置读取器。

攻略库位于 ~/.dsh/team-game/app/guides/（可由 autoplay-guides 专家刷新），
安装版 Resources/guides/ 内附一份默认基线。所有读取失败都回退到内置默认策略，
保证攻略是增强而不是主链路依赖。
"""
import json
import os
from pathlib import Path

USER_GUIDES_DIR = Path.home() / ".dsh/team-game/app/guides"
BUNDLE_GUIDES_DIR = Path(__file__).resolve().parent / "guides"

DEFAULTS = {
    "progressAnchor": {"eps": 0.35, "threshold": 7, "anchorEps": 2.0, "basis": "net_progress"},
    "escapeLadder": {"first": "repath", "order": ["repath", "jump", "backoff"]},
    "escapeRepath": {"trueStop": True, "reuseGoal": True, "clearControls": True},
    "pathfinderPatch": {"diagonalJumpReturn": True, "upstreamPR": 393},
    "giveUpAfter": {"maxLadderCycles": 3, "onExhaust": "report_unreachable"},
    "movements": {"liquidCost": 4, "allowWater": False, "priority": "dry_landing",
                  "canDig": True, "digCost": 4, "placeCost": 12,
                  "allow1by1towers": True, "dontMineUnderFallingBlock": True,
                  "allowParkour": False, "maxDropDown": 3,
                  "thinkTimeout": 8000, "tickTimeout": 40, "searchRadius": 192},
    "navigator": {"engine": "mineflayer-pathfinder", "goal": "GoalNear"},
}

HINT = ("攻略：看净进展而非帧间抖动；卡住先重规划路径，再单次跳跃，最后后退转向；"
        "优先干燥落脚点，避开水域与红色怪物，阶梯用尽换目标不无限瞎跳")


def policy_path():
    """优先用户可刷新目录，其次安装版内置基线。"""
    for d in (USER_GUIDES_DIR, BUNDLE_GUIDES_DIR):
        p = d / "mc_guide_policy.json"
        if p.is_file():
            return p
    return USER_GUIDES_DIR / "mc_guide_policy.json"


_CACHE = {"path": None, "mtime": None, "policy": None}


def load_policy(path=None):
    """把攻略策略 JSON 归并到默认配置上；按 mtime 缓存，文件刷新后自动生效。"""
    p = Path(path) if path else policy_path()
    if path is None:
        try:
            mtime = p.stat().st_mtime
        except OSError:
            mtime = None
        if _CACHE["policy"] is not None and _CACHE["path"] == str(p) and _CACHE["mtime"] == mtime:
            return json.loads(json.dumps(_CACHE["policy"]))
    out = json.loads(json.dumps(DEFAULTS))
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        for rule in data.get("rules") or []:
            name, cfg = rule.get("name"), rule.get("config")
            if not name or not isinstance(cfg, dict):
                continue
            if name in out and isinstance(out[name], dict):
                out[name].update(cfg)
    except (OSError, ValueError, TypeError):
        pass
    if path is None:
        _CACHE.update({"path": str(p), "mtime": mtime, "policy": json.loads(json.dumps(out))})
    return out


def progress_cfg(policy=None):
    return (policy or load_policy())["progressAnchor"]


def anchor_eps(policy=None):
    try:
        return max(0.5, float((policy or load_policy())["progressAnchor"].get("anchorEps", 2.0)))
    except (TypeError, ValueError):
        return 2.0


def movements_cfg(policy=None):
    return (policy or load_policy())["movements"]


def escape_repath_cfg(policy=None):
    return (policy or load_policy())["escapeRepath"]


def pathfinder_patch_cfg(policy=None):
    return (policy or load_policy())["pathfinderPatch"]


def escape_order(policy=None):
    order = (policy or load_policy())["escapeLadder"].get("order") or DEFAULTS["escapeLadder"]["order"]
    return [x for x in order if x in ("repath", "jump", "backoff")] or DEFAULTS["escapeLadder"]["order"]


def max_ladder_cycles(policy=None):
    try:
        return max(1, int((policy or load_policy())["giveUpAfter"].get("maxLadderCycles", 3)))
    except (TypeError, ValueError):
        return 3


def guide_hint():
    return HINT


def knowledge_titles():
    """列出当前已入库的攻略标题，供 UI / 日志展示。"""
    out = []
    for d in (USER_GUIDES_DIR, BUNDLE_GUIDES_DIR):
        try:
            for p in sorted(d.glob("*.md")):
                for line in p.read_text(encoding="utf-8").splitlines()[:8]:
                    if line.startswith("title:"):
                        t = line.split(":", 1)[1].strip()
                        if t not in out:
                            out.append(t)
                        break
        except OSError:
            continue
    return out


MC_AUTO_INSTRUCTION = "根据画面自主选择游戏目标，持续评估进展并更新任务。"


def view_instruction(instruction, kind, provider):
    """保留当前任务，并说明画面来源。仅 Ollama 的示意图提示需要 JSON。"""
    if kind == "voxel":
        return "这是机器人第一人称体素简图，缺少实体和界面。 " + instruction
    if kind == "offscreen":
        return "这是机器人的第一人称游戏画面。 " + instruction
    if kind == "schematic":
        task = "这是机器人周围的状态示意图，上方代表前进方向，黄色代表机器人，蓝色代表水域。 " + instruction
        if provider == "ollama":
            task += " 只输出合法动作 JSON，把要按的键放进 keys_33ms。"
        return task
    return instruction
