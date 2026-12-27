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


# The background actor uses the latest player state, not old pathfinder benchmarks.
FIRST_DAY = "https://www.minecraft.net/en-us/article/how-survive-your-first-day"
FIRST_DAY_NOTE = ("生存开局先找可达的天然树干，采下原木后靠近拾取。确认背包有原木再合成木板，"
                  "备足木板再做工作台和木棍。不能把看见树、走路或挥手当成已取得材料。")
SEARCH_PROMPT = """你是 Minecraft Java 生存攻略检索员。依据背包、模式、当前瓶颈选择一个最近可验收的子问题。
空背包先查如何从当前环境找到并取得首批原木，困在低处时先查怎样安全回到地表。
有材料后再查对应的合成条件。优先官方教程与 Minecraft Wiki。不要查下载、商品、
服务器列表、机器人插件、寻路器源码或开发报错。只选公开玩法主题，不输出坐标、玩家和服务器信息。"""
TOPICS = {
    "surface": ("Minecraft survival cave safe staircase back to surface daylight",
                ("cave", "surface", "stair", "地表", "洞穴", "台阶")),
    "wood": ("Minecraft survival first day gather wood tree logs planks",
             ("tree", "logs", "wood", "原木", "木板", "树干")),
    "craft": ("Minecraft crafting planks sticks crafting table recipe",
              ("planks", "sticks", "crafting table", "木板", "木棍", "工作台")),
}


def relevant_hit(text, topic):
    import re
    if not isinstance(text,str) or '<|' in text:
        return False
    low=text.lower()
    if not re.search(r'https://(?:[a-z0-9-]+\.)*minecraft\.(?:net|wiki)(?=\s|/|$)',low):
        return False
    if any(v in low for v in ('download','下载','pathfinder','microsoft store','服务器列表')):
        return False
    return sum(word in low for word in TOPICS[topic][1]) >= 2


def survival_guide(state, *, cache_dir=None):
    """Only send fixed public keywords to search. Keep retrieval off the turn loop."""
    import tempfile
    import time
    import qwen_planner as qwen
    inventory=state.get('inventory') or []
    if isinstance(inventory, dict):
        inventory = inventory.items()
    materials=sorted({name for name,n in inventory if n and name.endswith(('_log','_planks','_stem'))})
    facts=dict(hasWood=bool(materials),treesNearby=bool(state.get('trees')),
               mode=state.get('gameMode'),version=state.get('gameVersion'))
    fallback='craft' if materials else 'wood' if facts['treesNearby'] else 'surface'
    path=(cache_dir or USER_GUIDES_DIR)/('survival-'+fallback+'.json')
    try:
        old=json.loads(path.read_text())
        if old.get('facts')==facts and time.time()-old['time']<(21600 if old.get('hits') else 1800):
            return old
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        pass
    topic=fallback
    schema=dict(type='object',additionalProperties=False,required=['topic'],
                properties=dict(topic=dict(type='string',enum=list(TOPICS))))
    source='inventory'
    try:
        result=qwen.send_plan(dict(model=qwen.MODEL,stream=False,temperature=0,
            max_tokens=48,enable_thinking=False,response_format=dict(type='json_schema',
            json_schema=dict(name='guide_topic',strict=True,schema=schema)),
            messages=[dict(role='system',content=SEARCH_PROMPT),
                      dict(role='user',content=json.dumps(facts,ensure_ascii=False))]))
        choice=result['topic']
        if choice in TOPICS and (choice!='craft' or materials):
            topic=choice
            source='Qwen'
    except (OSError,ValueError,KeyError,TypeError):
        pass
    query=TOPICS[topic][0]
    try:
        raw=qwen.search(query)
        hits=[hit[:360] for hit in raw if relevant_hit(hit,topic)][:2]
        outcome='matched' if hits else 'no_relevant_results'
    except (OSError,ValueError):
        hits=[]
        outcome='search_failed'
    data=dict(time=time.time(),facts=facts,topic=topic,selector=source,query=query,hits=hits,
              outcome=outcome,reference=FIRST_DAY,summary=FIRST_DAY_NOTE)
    try:
        path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile('w',dir=path.parent,delete=False) as f:
            json.dump(data,f,ensure_ascii=False,indent=2)
        os.replace(f.name,path)
    except OSError:
        pass
    return data
