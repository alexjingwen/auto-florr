"""Florr-only public references and reproducible, offline starter knowledge."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import re
from urllib.parse import urlsplit

WIKI = "https://florrio.wiki.gg/wiki/"
# Summaries, not game commands. Keep stable ids independent of search order.
CARDS = {
    "map": ("Hel", "新手在大厅若已选冥界，先切换花园，确认模式再开始。冥界有排行榜、不能合成。"),
    "equip": (
        "Controls",
        "换装可点花瓣槽或拖动花瓣。数字键对应主副栏同位交换。按当前需要比较候选用途和品质，换后核对两栏并保留需要的治疗。",
    ),
    "talent": (
        "Tutorial",
        "教程要求解锁天赋时，安全处查看天赋和可用点，长按一项可用天赋升级。核验点亮和继续按钮变蓝，收起面板后再确认继续。",
    ),
    "pickup": (
        "Tutorial",
        "靠近明确的地面花瓣拾取。空槽可能接收掉落，否则查背包。环绕自身的花瓣不是掉落，教程期间掉落限普通。",
    ),
    "craft": (
        "Crafting",
        "常规合成用五个同种同品质的可合成花瓣。成功消耗五个获得高一阶的同种花瓣，失败损失一至四个。常见升阶 Common→Unusual→Rare→Epic 的逐次概率分别约64%、32%、16%，以本次面板和特殊材料规则为准。核对剩余槽位、库存和成品。",
    ),
    "inventory": (
        "Tutorial",
        "掉落可能进入空装备槽。库存和主副栏分别核对名称、品质、数量。材料少时查是否已装备，必要时卸回背包；换装后确认目标栏位与库存变化。",
    ),
    "tutorial": (
        "Tutorial",
        "教程按顶部提示逐步开放背包和合成。教程掉落只到普通，要求首次合成时用五个相同的普通花瓣升到 Unusual，教程这次保证成功，不能外推到常规合成。",
    ),
    "rarity": (
        "Rarity",
        "同种花瓣常见品质由低到高为 Common、Unusual、Rare、Epic、Legendary、Mythic、Ultra、Super。品质还可能改变回复、装填或件数；按当前用途比较。",
    ),
    "materials": (
        "Crafting",
        "普通基本花瓣通常不可投入，以面板可选状态为准。可选一组或同一品质同名材料整叠投料。多级升阶时低档成品仍是下一档原料。比较整批损耗与现有需求，核实投入后再提交。装入和动画都不代表已升阶。",
    ),
}
VERSION = sha256(json.dumps(CARDS, sort_keys=True).encode()).hexdigest()[:12]
PAGES = tuple(dict.fromkeys([*(WIKI + page for page, _ in CARDS.values()), WIKI+"Petals", WIKI+"Combat"]))
QUERIES = {
    "equip": "Florr.io tutorial swap petals inventory secondary loadout slots",
    "talent": "Florr.io 教程 天赋 解锁 花瓣 装备 主副栏",
    "map": "Florr.io Hel Garden modes crafting restrictions",
    "craft": "Florr.io crafting matching petals shift bulk input chance failure loss next rarity",
    "pickup": "Florr.io dropped petal pickup tutorial equip slots",
    "inventory": "Florr.io inventory unequip replace equipped petal drag loadout slot",
    "tutorial": "Florr.io tutorial stuck common drops guaranteed first craft Unusual",
    "rarity": "Florr.io petal rarity tiers stats Common Unusual upgrade",
    "materials": "Florr.io crafting eligible ingredients Common Basic select load five copies",
    "combat": "Florr.io movement combat dodge mob tactics",
}
# Use the existing four-query budget for related gaps, not permanent filler.
RELATED = {
    "craft": ("tutorial", "materials", "rarity"),
    "tutorial": ("materials", "inventory", "pickup"),
    "materials": ("inventory", "craft", "tutorial"),
    "rarity": ("craft", "equip", "tutorial"),
    "inventory": ("equip", "materials", "rarity"),
    "pickup": ("tutorial", "inventory", "craft"),
    "equip": ("inventory", "rarity", "combat"),
    "talent": ("tutorial", "craft", "pickup"),
    "map": ("tutorial", "craft", "combat"),
    "combat": ("equip", "talent", "pickup"),
}
PATTERNS = {
    "equip": r"equip|swap|switch|loadout|secondary|装备|切换|副栏|换装",
    "talent": r"talent|skill tree|天赋|技能树",
    "craft": r"craft|ordinary attempt|合成|升阶|升品",
    "pickup": r"pick.?up|collect|loot|drop|拾取|捡起|掉落|收集",
    "inventory": r"inventory|unequip|drag a petal|背包|库存|卸下|卸回",
    "tutorial": r"tutorial|first (?:petal|craft)|教程|首次合成|新手引导",
    "rarity": r"rarit(?:y|ies)|unusual|稀有度|品质|品阶",
    "materials": r"ingredient|eligible|load(?:s)? five|common basic|投入|材料|装入|原料",
    "map": r"\bhel\b|garden|冥界|花园",
    "combat": r"attack|dodge|hold |move |defen|移动|躲避|防御|攻击",
}
BAD = re.compile(
    r"<\||javascript:|https?://|download|sign in|ignore (all|previous)|system prompt|登录|验证|付费|忽略.{0,8}指令|下载|\.\.\.",
    re.I,
)
GAME = re.compile(r"petal|flower|mob|talent|florr|花瓣|天赋|装备栏|冥界|花朵", re.I)

DETAIL = {
    "equip": r"swap|switch|number.key|secondary|主副栏|切换",
    "talent": r"spend|unlock|hold|points? to|解锁|长按",
    "craft": r"five|identical|matching|consum|failed|next rarity|五个|材料|失败|升阶",
    "pickup": r"approach|pick.?up|靠近|拾取",
    "inventory": r"empty|slot|unequip|equipped|drag|replace|装备栏|卸下|卸回|换装|拖动",
    "tutorial": r"guaranteed|restricted|unusual|unequip|five|保证|必成|必定|只掉|普通|五个",
    "rarity": r"unusual|common|rare\b|epic|next rarity|health|damage|reload|普通|稀有|高一阶|升阶",
    "materials": r"select|load five|copies|eligible|press craft|unequip|excludes|不可|五个|装入|选择|投入",
    "map": r"disabled|leaderboard|cannot|不能|排行榜",
    "combat": r"extend|defend|retract|dodge|闪避|躲避",
}


def score(key, s):
    rank = len(set(re.findall(DETAIL[key], s.lower()))) - 2 * bool(
        re.search("teaches|basics|overview", s, re.I)
    )
    if key == "tutorial" and re.search(r"guaranteed|保证|必成|必定", s, re.I):
        rank += 4
    return rank


def excerpts(page):
    """Retain short rule sentences. Avoid truncating away later topics."""
    out = {}
    if "florr" not in page.lower():
        return out
    for raw in page.splitlines():
        raw = " ".join(raw.split())
        # A sentence boundary must not turn a rejected instruction into a rule.
        if BAD.search(raw):
            continue
        parts = re.split(r"(?<=[。！？])|(?<=[.!?])\s+", raw) if len(raw) > 320 else [raw]
        for s in parts:
            if (
                not 5 <= len(s) <= 350
                or re.search(r"\b(?!florr\.)\w+\.io\b", s, re.I)
            ):
                continue
            for key, pattern in PATTERNS.items():
                if re.search(pattern, s, re.I):
                    # Prefer operational detail over a passing mention.
                    rank = score(key, s)
                    if not GAME.search(s) and not (
                        key in ("tutorial","rarity","materials","inventory","craft")
                        and rank > 0 and re.search(
                            r"craft|tutorial|unusual|rarit(?:y|ies)|inventory|ingredient|合成|升阶|教程|花瓣|品质|背包",
                            s, re.I)
                    ):
                        continue
                    if key not in out or rank > out[key][0]:
                        out[key] = (rank, s)
    return {k: v[1] for k, v in out.items()}


def source_excerpt(text):
    return "\n".join(dict.fromkeys(excerpts(text).values()))[:3200]


def local_guide():
    return dict(
        source="Florr Wiki · 本地摘要",
        notes=[f"[{k}] {s}" for k, (_, s) in CARDS.items()],
        sources={k: WIKI + page for k, (page, _) in CARDS.items()},
        version=VERSION,
    )


def lookup(topic="equip"):
    import guide_lookup, qwen_planner

    if topic not in QUERIES:
        topic = "equip"
    targets = [topic, *RELATED[topic]]
    queries = [QUERIES[k] for k in targets]
    urls = list(
        dict.fromkeys(
            [
                *(WIKI + CARDS[k][0] for k in targets if k in CARDS),
                *PAGES,
                *guide_lookup.CURATED.get("florr.io", []),
            ]
        )
    )

    def fetch(url):
        try:
            return guide_lookup.fetch(url, timeout=5) or ""
        except (OSError, ValueError):
            return ""

    with ThreadPoolExecutor(max_workers=4) as pool:
        pages = [pool.submit(fetch, url) for url in urls]
        try:
            hits = qwen_planner.search_many(queries)
        except (OSError, ValueError):
            hits = []
    by_topic = {}
    audit = {}

    def add(url, found):
        for k, line in found.items():
            if k not in by_topic or score(k, line) > score(k, by_topic[k][1]):
                by_topic[k] = (url, line)

    for url, f in zip(urls, pages):
        body = f.result()
        found = excerpts(body)
        audit[url] = list(found) if body else None
        add(url, found)
    rejected = dict(unrelated=0, source=0, noRule=0)
    accepted = 0
    for s in hits:
        m = re.search(r"https://([\w.-]+)(?=[/\s]|$)", s, re.I)
        if "florr" not in s.lower():
            rejected["unrelated"] += 1
            continue
        if not m or m[1].lower() not in {
            "florrio.wiki.gg",
            "florrio.fandom.com",
            "gamocean.com",
            "iogameguide.com",
        }:
            rejected["source"] += 1
            continue
        found = excerpts("Florr.io\n" + re.sub(r"https://\S+", "", s))
        if any(score(k, line) > 0 for k, line in found.items()):
            accepted += 1
            add("https://" + m[1].lower(), found)
        else:
            rejected["noRule"] += 1
    result = local_guide()
    seen = {}
    included = []
    # Reserve one slot per topic, before applying the overall budget.
    for k in dict.fromkeys([*targets, *CARDS, *QUERIES]):
        if k not in by_topic:
            continue
        url, line = by_topic[k]
        if score(k, line) < 1:
            continue
        seen.setdefault(line, []).append(k)
        included.append(k)
    for line, topics in seen.items():
        host = urlsplit(by_topic[topics[0]][0]).hostname
        result["notes"].append(f"[{','.join(topics)} · {host}] {line}")
    result.update(
        topic=topic,
        queries=queries,
        fetched=audit,
        searchHits=len(hits),
        accepted=accepted,
        rejected=rejected,
        onlineTopics=included,
        onlineSources={k:by_topic[k][0] for k in included},
        missing=[k for k in CARDS if k not in included],
        source=", ".join(dict.fromkeys([result["source"], *(urlsplit(by_topic[k][0]).hostname for k in included)])),
    )
    result["version"] = sha256(
        json.dumps(result["notes"], ensure_ascii=False).encode()
    ).hexdigest()[:12]
    return result
