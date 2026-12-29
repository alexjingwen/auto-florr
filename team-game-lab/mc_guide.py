#!/usr/bin/env python3
"""AutoPlay 攻略官产出的策略配置读取器。

攻略库位于 ~/.dsh/team-game/app/guides/（可由 autoplay-guides 专家刷新），
安装版 Resources/guides/ 内附一份默认基线。所有读取失败都回退到内置默认策略，
保证攻略是增强而不是主链路依赖。
"""
import json
import os
import re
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


# The background actor uses the latest player state, not old pathfinder benchmarks.
FIRST_DAY = "https://www.minecraft.net/en-us/article/how-survive-your-first-day"
FIRST_DAY_NOTE = ("生存开局先找可达的天然树干，采下原木后靠近拾取。确认背包有原木再合成木板，"
                  "备足木板再做工作台和木棍。不能把看见树、走路或挥手当成已取得材料。")
SEARCH_PROMPT = """你是 Minecraft Java 生存攻略检索员。依据背包、模式、当前瓶颈选择一个最近可验收的子问题。
空背包先查如何从当前环境找到并取得首批原木，已有可采集资源时优先查资源用途，找不到资源且困在低处时再查如何回到地表。
有材料后再查对应的合成条件。优先官方教程与 Minecraft Wiki。不要查下载、商品、
服务器列表、机器人插件、寻路器源码或开发报错。只选公开玩法主题，不输出坐标、玩家和服务器信息。"""
TOPICS = {
    "tools": ("Minecraft survival tools pickaxe harvesting stone ores upgrades",
              ("pickaxe","stone","mining","tool","石镐","采矿","工具")),
    "surface": ("Minecraft survival cave safe staircase back to surface daylight",
                ("cave", "surface", "stair", "地表", "洞穴", "台阶")),
    "wood": ("Minecraft survival first day gather wood tree logs planks",
             ("tree", "logs", "wood", "原木", "木板", "树干")),
    "craft": ("Minecraft crafting planks sticks crafting table recipe",
              ("planks", "sticks", "crafting table", "木板", "木棍", "工作台")),
}


# Text labels are evidence of an edition or release. A bare number can be a
# duration, a coordinate or a publication date, and URL paths are not prose.
_RELEASE = r'[0-9]{1,3}(?:\.[0-9]{1,3}){1,2}(?!\d|\.\d)'
_VERSION_LABEL = re.compile(
    r'(?:(?<![a-z])(?:minecraft|java(?:\s+edition|版)?|version|v|only (?:in|for)|added in)'
    r'|我的世界|版本)\s*[:：]?\s*(' + _RELEASE + r')(?!\s*(?:秒|格|米|s(?:ec(?:ond)?s?)?\b))'
    r'|(?<![\d.])(' + _RELEASE + r')(?=\s*版)', re.I)
_OTHER_EDITION = re.compile(
    r'\bbedrock\s+(?:edition|only|guide|version|\d+\.\d+)\b'
    r'|\b(?:minecraft|for|on|in)\s+bedrock\b(?!\s+(?:layer|blocks?)\b)'
    r'|\b(?:minecraft|java(?: edition)?|\d+\.\d+(?:\.\d+)?)\s+(?:snapshot|preview|beta)\b'
    r'|\b(?:preview|snapshot|beta)\s+(?:build|version|\d+)\b'
    r'|\b(?:pre[ -]?release|release candidate|(?:rc|pre)\s*\d+|\d{2}w\d{2}[a-z])\b'
    r'|基岩版|快照版|预览版|预发布版|候选版', re.I)


def _compatible_guide(text, version):
    if not isinstance(text, str):
        return False
    prose = re.sub(r'https?://\S+', ' ', text, flags=re.I)
    if _OTHER_EDITION.search(prose):
        return False
    return all((prefix or suffix) == version for prefix, suffix in _VERSION_LABEL.findall(prose))


def relevant_hit(text, topic):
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
    materials=sorted({name for name,n in inventory if n and name.endswith(('_log','_planks','_stem'))})
    timber=any(o.get('kind')=='gather' and o.get('name','').endswith(('_log','_stem'))
               for o in state.get('options',[]))
    useful=sorted({o['name'] for o in state.get('options',[]) if o.get('uses')})
    facts=dict(revision=5,station=state.get('workstation'),ingredients=useful,hasWood=bool(materials),treesNearby=bool(state.get('trees')) or timber,
               mode=state.get('gameMode'),version=state.get('gameVersion'))
    fallback='tools' if facts['station'] else 'craft' if materials else 'wood' if facts['treesNearby'] else 'surface'
    path=(cache_dir or USER_GUIDES_DIR)/('survival-'+fallback+'.json')
    try:
        old=json.loads(path.read_text())
        if (old.get('facts')==facts and isinstance(old.get('hits'),list)
                and time.time()-old['time']<(1800 if old['hits'] else 180)
                and all(_compatible_guide(hit,facts['version']) for hit in old['hits'])):
            return old
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        pass
    topic=fallback
    schema=dict(type='object',additionalProperties=False,required=['topic'],
                properties=dict(topic=dict(type='string',enum=[fallback]+[key for key in TOPICS if key!=fallback])))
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
    queries=list(dict.fromkeys([query,TOPICS[fallback][0],
        'Minecraft survival wood planks crafting table recipe guide',
        '我的世界 生存 开局 原木 木板 工作台 合成 教程']))
    try:
        raw=qwen.search_many(queries)
        hits=[hit[:360] for hit in raw if _compatible_guide(hit,facts['version'])
              and any(relevant_hit(hit,key) for key in {topic,fallback,'craft'})][:4]
        outcome='matched' if hits else 'no_relevant_results'
    except (OSError,ValueError):
        hits=[]
        outcome='search_failed'
    data=dict(time=time.time(),facts=facts,topic=topic,selector=source,query=query,queries=queries,hits=hits,
              outcome=outcome,reference=FIRST_DAY,summary=FIRST_DAY_NOTE)
    try:
        path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile('w',dir=path.parent,delete=False) as f:
            json.dump(data,f,ensure_ascii=False,indent=2)
        os.replace(f.name,path)
    except OSError:
        pass
    return data


def live_guide(state):
    import guide_lookup
    guide=survival_guide(state)
    if guide['hits']:
        return guide
    if state.get('workstation'):
        url='https://www.digminecraft.com/tool_recipes/make_wooden_pickaxe.php'
    else:
        url='https://www.digminecraft.com/basic_recipes/make_crafting_table.php'
    body=guide_lookup.fetch(url,timeout=5) or ''
    lines=[]
    section_ok=True
    for line in body.splitlines():
        low=line.lower()
        recipe='planks' in low and ('crafting' in low or 'pickaxe' in low)
        if not _compatible_guide(line,state.get('gameVersion')):
            # fetch() strips HTML. A separate edition heading can scope the recipe below.
            if not recipe:
                section_ok=False
            continue
        if re.search(r'\bjava(?:\b|版)',low):
            section_ok=True
        if section_ok and recipe and '<|' not in line:
            lines.append(' '.join(line.split())[:350])
    if lines:
        return dict(guide,hits=[url+' '+max(lines,key=len)],outcome='direct_recipe')
    return guide


def guide_snapshot(reader,state):
    key=(state.get('workstation'),state.get('gameVersion'),state.get('gameMode'),bool(state.get('trees')),
         tuple(sorted(o['name'] for o in state.get('options',[]) if o.get('uses'))),
         any(n and name.endswith(('_log','_planks','_stem')) for name,n in state.get('inventory',[])))
    result=reader.read(key,state,ttl=180)
    return result or dict(time=0,selector='cache',topic='initial',query='',hits=[],reference=FIRST_DAY,
                          summary=FIRST_DAY_NOTE,outcome=reader.error or 'search_pending')
