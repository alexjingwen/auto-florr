from knowledge_intake53 import fetch
from pathlib import Path
import concurrent.futures as cf, re


def get(slug):
    try:
        lines = fetch(slug, Path("cache"))
        print(
            slug,
            len(lines),
            [
                (i, x[:105])
                for i, x in enumerate(lines)
                if re.search(
                    "smelt|ore| pickaxe|iron| netherite|diamonds|equip|fuel|prevent|blocking",
                    x,
                    re.I,
                )
            ][:10],
            flush=True,
        )
    except Exception as e:
        print(slug, type(e).__name__)


slugs = [
    "taking-inventory--chestplate",
    "taking-inventory-pickaxe",
    "block-week-iron-ore",
    "block-week--blast-furnace",
    "taking-inventory--shield",
    "trial-chambers-weapons-and-armor",
    "block-week-furnace",
    "taking-inventory--iron-ingot",
    "taking-inventory--netherite-ingot",
    "how-survive-your-first-day",
    "block-week-diamond-ore",
    "taking-inventory--raw-iron",
    "block-week--furnace",
]
import knowledge_intake53 as intake

intake.TOPICS.update({s: (s, "", "") for s in slugs})
if __name__ == "__main__":
    with cf.ThreadPoolExecutor(3) as pool:
        list(pool.map(get, slugs))
