"""Small, source-bound batches for the offline Qwen knowledge editor."""

import json, re, time, urllib.request
from html.parser import HTMLParser
from pathlib import Path

BASE = "https://www.minecraft.net/en-us/article/"
TOPICS = {
    "flesh": ("taking-inventory--rotten-flesh", "hunger", "临时食物的代价"),
    "sources": ("how-minecraft", "food", "可获取的食物"),
    "interact": ("minecraft-controls", "objects in the world", "与世界物体互动"),
    "space": (
        "minecraft-snapshot-24w33a",
        "normally don.t stack together",
        "整理物品栏的前提",
    ),
    "health": (
        "health-minecraft",
        "hunger|starv|eat |health regenerat|replenish|food poison",
        "饥饿与生命恢复，区分食物与原料",
    ),
    "terrain": (
        "health-minecraft",
        "falling|fall from|underwater|drowning|cliff",
        "坠落、深水与着陆风险，站得住不代表摔下去能活",
    ),
    "defense": (
        "how-survive-your-first-night-minecraft",
        "zombie|skeleton|arrow|creeper|retreat|shelter",
        "敌人出现后的应对，分清接触伤害和远程威胁",
    ),
    "tools": (
        "how-survive-your-first-day",
        "wood|logs|pickaxe|stone|tools",
        "开局获得木材和石料的前提与产物",
    ),
    "craft": (
        "how-craft",
        "crafting table|inventory|planks|recipe",
        "区分物品栏、工作台、合成与放置的可见结果",
    ),
    "explore": (
        "exploring-minecraft",
        "food|pickaxe|weapon|shield|shelter|stuck|fall",
        "出行准备，如何取舍携带的物资和工具",
    ),
    "farm": (
        "taking-inventory--seeds",
        "seed|grass|wheat|hoe|farmland",
        "种子从何得到，区分草和草方块，什么时候才能获得食物",
    ),
    "shield": (
        "taking-inventory--shield",
        "shield|block|arrow|attack",
        "盾牌何时和如何起作用，有什么例外",
    ),
    "food": (
        "taking-inventory--bread",
        "bread|wheat|food|hunger",
        "小麦做成可吃食物需要什么条件",
    ),
}


class Article(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.current = None
        self.main = False
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("nav", "script", "style", "footer", "header"):
            self.skip += 1
        if tag == "main":
            self.main = True
        if tag in ("p", "li"):
            self.current = []

    def handle_endtag(self, tag):
        if tag in ("p", "li") and self.current is not None:
            line = " ".join("".join(self.current).split())
            if not self.skip and len(line) >= 30:
                self.parts.append((self.main, line))
            self.current = None
        if tag == "main":
            self.main = False
        if tag in ("nav", "script", "style", "footer", "header"):
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data):
        if self.current is not None and not self.skip:
            self.current.append(data)


def article(html):
    parser = Article()
    parser.feed(html)
    lines = [line for inside, line in parser.parts if inside] or [
        line for _, line in parser.parts
    ]
    return list(dict.fromkeys(lines))


def fetch(slug, cache, age=7 * 86400):
    if slug not in {v[0] for v in TOPICS.values()}:
        raise ValueError("unknown source")
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    file = cache / (slug + ".json")
    if file.exists() and time.time() - file.stat().st_mtime < age:
        return json.loads(file.read_text())
    url = BASE + slug
    req = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 (compatible; AutoPlay/1.0; research)"}
    )
    with urllib.request.urlopen(req, timeout=12) as res:
        if not res.geturl().startswith(BASE):
            raise ValueError("unexpected source")
        lines = article(res.read(2800000).decode("utf-8", "ignore"))
    if len(lines) < 2:
        raise ValueError("empty article")
    tmp = file.with_suffix(".tmp")
    tmp.write_text(json.dumps(lines, ensure_ascii=False))
    tmp.replace(file)
    return lines


def batch(topic, cache):
    slug, pattern, focus = TOPICS[topic]
    lines = fetch(slug, cache)
    candidates = [(i, s) for i, s in enumerate(lines) if re.search(pattern, s, re.I)]
    if not candidates:
        raise ValueError("no relevant paragraphs")
    chosen = []
    left = 3200
    for i, line in sorted(
        candidates, key=lambda x: -len(re.findall(pattern, x[1], re.I))
    ):
        if len(line) > left:
            continue
        chosen.append((i, line))
        left -= len(line)
        if len(chosen) == 6:
            break
    if not chosen:
        raise ValueError("no complete paragraph fits")
    return {
        f"p{i + 1}": dict(kind="web", url=BASE + slug, text=s, focus=focus)
        for i, s in sorted(chosen)
    }
