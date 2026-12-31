"""Ask Qwen to ground additional cards on the installed game's recipes and official articles."""

import json, os, zipfile, sqlite3
from pathlib import Path
import topics53, learn53, game_knowledge as kb
from fetch56 import intake

sources = {
    "smith": (
        "smithing-table",
        "upgrade diamond gear",
        "钻石装备升级到下界合金装备的工作站和条件",
    ),
    "upgrade": (
        "trails-tales-update-out-today-java",
        "also requires a Netherite Upgrade",
        "锻造模板在装备升级中的作用和前提",
    ),
    "ore": (
        "caves---cliffs--part-i-out-today-java",
        "ores that are smeltable",
        "开采可熔炼矿石时获得何种形态",
    ),
    "smelt": (
        "block-week-furnace",
        "Smelting requires",
        "熔炉燃料可以有哪些，先确认原文举例",
    ),
}


def local():
    base = Path.home() / ".minecraft/versions/26.1/26.1.jar"
    with zipfile.ZipFile(base) as z:
        for name in (
            "iron_ingot_from_smelting_raw_iron",
            "stone_pickaxe",
            "iron_pickaxe",
            "iron_chestplate",
            "shield",
            "netherite_pickaxe_smithing",
        ):
            key = f"data/minecraft/recipe/{name}.json"
            if key not in z.namelist():
                continue
            recipe = json.loads(z.read(key))
            yield {
                name: dict(
                    kind="aggregate",
                    scope="本机 Java 26.1 配方统计",
                    counts=dict(recipes=1),
                    text="现场游戏 Java 26.1 配方记录 "
                    + name
                    + " "
                    + json.dumps(recipe, ensure_ascii=False),
                    focus="如该配方可用，准确写出输入、成品和工艺。保留物品英文ID，不要编造当前持有。",
                )
            }


def run():
    os.environ["QWEN_LAB_PORT"] = "11439"
    dst = Path("late.db")
    if not dst.exists():
        with sqlite3.connect("stage.db") as f, sqlite3.connect(dst) as t:
            f.backup(t)
    topics53.TOPIC.update(sources)
    intake.TOPICS.update(sources)
    topics53.run(dst, Path("cache"), list(sources))
    with kb.connect(dst) as db:
        for ev in local():
            try:
                print(
                    list(ev),
                    kb.maintain(
                        db,
                        "minecraft",
                        ev,
                        planner=learn53.grounded,
                        model=learn53.MODEL,
                    ),
                    flush=True,
                )
            except ValueError as ex:
                print("skip", str(ex)[:90], flush=True)


if __name__ == "__main__":
    run()
