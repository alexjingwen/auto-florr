from fetch56 import intake
import topics53, os
from pathlib import Path

src = {
    "mineIron": (
        "taking-inventory-pickaxe",
        "stone pick lets",
        "有石镐时采集铁矿的工具条件，不臆测掉落物",
    ),
    "process": ("block-week-furnace", "Smelting requires", "熔炉工作需要的材料和燃料"),
    "ironUse": (
        "taking-inventory-pickaxe",
        "iron pick, which",
        "如何获得用于采钻石的镐，区分挖矿和冶炼",
    ),
    "defense": ("taking-inventory--shield", "six planks", "合成盾牌的材料数量"),
    "chest": (
        "taking-inventory--chestplate",
        "iron ingots",
        "铁胸甲合成的材料和数量，区分不同材料",
    ),
    "armor": (
        "trial-chambers-weapons-and-armor",
        "full set of iron",
        "铁护甲的优点与前提",
    ),
    "nextOre": (
        "taking-inventory-pickaxe",
        "iron pick, which",
        "开采钻石和升级工具的工具条件",
    ),
    "advanced": (
        "trial-chambers-weapons-and-armor",
        "diamond armor",
        "钻石护甲的来源与优势",
    ),
    "blast": (
        "block-week--blast-furnace",
        "five iron",
        "高炉的合成材料，不添加原文无依据的条件",
    ),
    "late": (
        "taking-inventory--netherite-ingot",
        "Four of each",
        "下界合金锭合成原料和数量",
    ),
}
if __name__ == "__main__":
    os.environ["QWEN_LAB_PORT"] = "11439"
    topics53.TOPIC.update(src)
    topics53.run(Path("stage.db"), Path("cache"), list(src))
