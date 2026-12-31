"""Re-ground ambiguous item tag names with the installed game's full tag evidence."""

from late56 import *
import re


def run():
    os.environ["QWEN_LAB_PORT"] = "11439"
    dst = Path("vetted.db")
    if not dst.exists():
        with sqlite3.connect("reviewed.db") as stage, sqlite3.connect(dst) as reviewed:
            db = kb.connect(dst)
            db.close()
            # Retain the reviewed prefix only. The live append-only DB is never edited here.
            reviewed.executemany(
                "INSERT INTO revisions VALUES(?,?,?,?,?,?)",
                stage.execute(
                    "SELECT * FROM revisions WHERE game='minecraft' AND seq<=44"
                ),
            )
    with (
        kb.connect(dst) as db,
        zipfile.ZipFile(Path.home() / ".minecraft/versions/26.1/26.1.jar") as z,
    ):
        for ev in local():
            name = next(iter(ev))
            if name not in ("iron_chestplate", "netherite_pickaxe_smithing"):
                continue
            e = ev[name]
            tags = set(re.findall(r"#minecraft:([a-z0-9_]+)", e["text"]))
            for ident in sorted(tags):
                path = "data/minecraft/tags/item/" + ident + ".json"
                if path in z.namelist():
                    values = json.loads(z.read(path))["values"]
                    e["text"] += (
                        " 标签 #minecraft:"
                        + ident
                        + " 对应的可用物品集合 "
                        + json.dumps(values)
                    )
            e["focus"] = (
                "仅限本机26.1配方。前提含实际输入物品，分清工具原料和成品。不要把已有该工具作为制作前提。标签展开时写实际物品ID，列举的可选原料不能误写成全部必需，不推断当前库存。"
            )
            spec = json.loads(z.read("data/minecraft/recipe/" + name + ".json"))
            if "pattern" in spec:
                from collections import Counter

                grid = [
                    [spec["key"].get(ch, "空") for ch in row] for row in spec["pattern"]
                ]
                counts = Counter(c for row in grid for c in row if c != "空")
                e["text"] = (
                    "本机 Java 26.1 配方解析: 工艺 "
                    + spec["type"]
                    + " 材料合计 "
                    + json.dumps(counts)
                    + " 产物 "
                    + spec["result"]["id"]
                )
                e["focus"] = (
                    "仅写合成成品与所需原料的总数，输出保留物品英文ID，禁止补全其他条件或排列。"
                )
            try:
                print(
                    name,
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
