"""Resolve a missing mechanic to a specific paragraph from the local source index."""

from knowledge_intake53 import BASE, fetch
from learn53 import grounded, MODEL
import game_knowledge as kb
from pathlib import Path
import sqlite3, re, argparse, os
from contextlib import closing

TOPIC = {
    "flesh": (
        "taking-inventory--rotten-flesh",
        "chance of giving you",
        "腐肉可能引起的副作用和短期补给，保留可能性，不写数量",
    ),
    "sources": (
        "how-minecraft",
        "apples, melons",
        "探索时可寻找哪些植物性食物，只写苹果和瓜类的食物来源，不推测掉落保证或回复数值",
    ),
    "cook": (
        "how-survive-your-first-day",
        "as fuel to cook",
        "有生肉时可用的烹饪燃料和用途",
    ),
    "drop": (
        "health-minecraft",
        r"fall from a tall cliff|falling from the roof",
        "从高处坠落风险与高度，落地是否一定存活",
    ),
    "ranged": (
        "how-survive-your-first-night-minecraft",
        "avoid their projectiles",
        "识别骷髅远程威胁与规避方式",
    ),
    "melee": (
        "how-survive-your-first-night-minecraft",
        r"dodge attacks",
        "应对近身攻击的可行做法",
    ),
    "table": (
        "how-survive-your-first-day",
        "make a crafting table",
        "有木板时制作工作台，区分放置",
    ),
    "planks": (
        "how-survive-your-first-day",
        "turn it into wood planks",
        "原木如何变成木板",
    ),
    "healing": (
        "health-minecraft",
        "nine drumsticks|nine or more|at least nine|nine full|9 or more",
        "饱食度图标和生命恢复条件，必须写清单位是鸡腿图标，不能把它当内部点数",
    ),
    "wood": (
        "how-survive-your-first-day",
        "trees and hit",
        "第一份木材的来源和所需工具，目标数量不是条件",
    ),
    "tools": (
        "how-survive-your-first-day",
        "sticks and planks",
        "制作工具的材料和作用",
    ),
    "stone": (
        "how-survive-your-first-day",
        "pickaxe to collect",
        "获取圆石的工具要求，示例数量不是条件",
    ),
    "shelter": (
        "how-survive-your-first-night-minecraft",
        "wall yourself",
        "夜间如何利用现有材料",
    ),
    "shield": ("taking-inventory--shield", "blocking attacks", "盾牌阻挡的方向和前提"),
    "food": ("taking-inventory--bread", "wheat", "面包原料和制作前提"),
    "swim": ("health-minecraft", "bubbles", "潜水风险信号和应对"),
    "grain": (
        "taking-inventory--seeds",
        "breaking|punching|tall grass",
        "什么植物能产生种子，保留原物种名称，不等同于草方块",
    ),
    "interact": (
        "minecraft-controls",
        "objects in the world",
        "如何对可见的工作台或箱子发起交互，区分瞄准和使用",
    ),
    "space": (
        "minecraft-snapshot-24w33a",
        "normally don.t stack together",
        "一般不同物品是否可以共同堆叠在一个格子，例外条件是什么",
    ),
    "chase": ("health-minecraft", "running for your life", "生存模式避免战斗的做法"),
}


def paragraph(topic, cache):
    name, pattern, focus = TOPIC[topic]
    lines = fetch(name, cache)
    matches = [(i, x) for i, x in enumerate(lines) if re.search(pattern, x, re.I)]
    if not matches:
        raise ValueError("no matching passage")
    i, s = max(matches, key=lambda t: len(re.findall(pattern, t[1], re.I)))
    if topic == "drop":
        s = s.split("Fall from the highest")[0].strip()
    return {f"p{i + 1}": dict(kind="web", url=BASE + name, text=s, focus=focus)}


def create(path):
    path = Path(path)
    if path.resolve() == kb.DB.resolve() or (path.exists() and path.samefile(kb.DB)):
        raise ValueError("stage on isolated copy")
    if not path.exists():
        with (
            sqlite3.connect(
                kb.DB.resolve().as_uri() + "?mode=ro", uri=True
            ) as original,
            sqlite3.connect(path) as dst,
        ):
            original.backup(dst)
    return kb.connect(path)


def run(path, cache, topics):
    with closing(create(path)) as db:
        for topic in topics:
            try:
                ev = paragraph(topic, cache)
                print(
                    topic,
                    kb.maintain(db, "minecraft", ev, planner=grounded, model=MODEL),
                    flush=True,
                )
            except Exception as ex:
                print("skip", topic, type(ex).__name__, str(ex)[:75], flush=True)


def main():
    parser = argparse.ArgumentParser(
        description="Offline source refresh. No in-game inputs."
    )
    parser.add_argument("topics", nargs="*", help=", ".join(TOPIC))
    parser.add_argument("--cache", type=Path, default=kb.ROOT / "knowledge-pages")
    parser.add_argument(
        "--review-stalls",
        action="store_true",
        help="Review the most recent repeated zero-input episode",
    )
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Append approved additions from this stage to the running database",
    )
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("QWEN_LAB_PORT", "11439"))
    )
    opts = parser.parse_args()
    if not set(opts.topics) <= TOPIC.keys():
        parser.error("unknown topic")
    os.environ["QWEN_LAB_PORT"] = str(opts.port)
    run(opts.stage, opts.cache, opts.topics or list(TOPIC))
    if opts.review_stalls:
        from observations53 import recent, windows

        last = next(reversed(list(windows(recent()))), None)
        if last:
            with closing(create(opts.stage)) as db:
                try:
                    print(
                        "review",
                        kb.maintain(
                            db, "minecraft", last, planner=grounded, model=MODEL
                        ),
                    )
                except ValueError as ex:
                    print("skip review", str(ex)[:75])
    if opts.apply:
        from publish53 import publish

        print(publish(opts.stage))


if __name__ == "__main__":
    main()
