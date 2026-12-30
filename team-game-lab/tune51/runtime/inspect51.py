"""Use independent Qwen labels to compare hovered evidence, including equipped items."""

import cv2
import re
import json
import florr_growth
import florr_status
from pathlib import Path
from equip50 import idle
from growth50 import digest, invoke, pointer, record, risk
from coach51 import observed, request, choice, details
from wardrobe51 import read_notes


def normalize(name):
    return re.sub(r"\s*[x×X]\s*\d+\s*$", "", name.strip())


def same_item(item, entry):
    tier = entry.get("tier", "").strip()
    prefix = {
        "普通": "",
        "罕见": "Unusual-",
        "稀有": "Rare-",
        "史诗": "Epic-",
        "传说": "Legendary-",
    }.get(tier)
    return prefix is not None and prefix + normalize(entry["name"]) == item


def proof(folder):
    return {
        e["item"]: e["data"]
        for e in read_notes(folder)
        if same_item(e["item"], e["data"])
    }


def save(folder, item, data, latest):
    entry = dict(
        item=item, data=data, verified=same_item(item, data), file=digest(latest)
    )
    with (folder / "evidence.jsonl").open("a") as f:
        print(json.dumps(entry, ensure_ascii=False), file=f)
    record("examine", **entry)
    return entry["verified"]


def inspect(live, k, path, im, obs, capture, move, cfg):
    folder = Path(cfg["dir"])
    info, src, dst = observed(obs)
    if not dst or not src:
        return idle(live, cfg, "等待完整背包")
    seen = proof(folder)
    options = {d: n for d, n in info["主栏"].items() if n not in seen}
    options.update({s: s for s in src if s not in seen})
    if not options:
        return idle(live, cfg, "已完成物品说明核验")
    plan = request(
        path,
        """作为配装指挥，你需要查阅主栏各物品实际说明及背包里不同机制的最高品质成品。确定调查顺序。与主栏同名的不同品阶不能混淆。最高优先级是尚不了解的主栏物品和背包内稀有成品，其次考虑有用的异名替代品。相同名称和品质的主栏物品只需查看一次。穿插调查当前装备与库存，避免说明框遮住下一张卡。用主栏格名指代已装备物品，完整物品名指代库存。只查阅，不交换，不给坐标。""",
        dict(**info, 已核实=list(seen), 调查选项=options),
        dict(
            compare=choice(dst),
            order=dict(
                type="array",
                minItems=min(len(options), 8),
                maxItems=min(len(options), 12),
                items=choice(list(options)),
            ),
        ),
        320,
    )
    record("survey2", plan=plan, file=digest(path))
    live.plans += 1
    for target in dict.fromkeys(plan["order"]):
        if live.cancel.is_set():
            return
        item = options[target]
        if item in seen:
            continue
        cur = capture("recheck")[k]
        current = florr_growth.read(cur)
        if (
            florr_status.classify(str(cur)) != "playing"
            or current.get("main") != obs.get("main")
            or risk(live, k, cv2.imread(cur))
        ):
            return idle(live, cfg, "场景或风险变化")
        live.feedback[k] = "Qwen · 查阅说明 · " + item
        cmd = invoke(live, k, cur, [target, plan["compare"]])
        if (
            not cmd
            or any(cmd["keys"])
            or not pointer(live, k, cmd, cv2.imread(cur), move, cfg)
        ):
            continue
        live.cancel.wait(0.4)
        latest = capture("hover")[k]
        if florr_status.classify(str(latest)) != "playing":
            return idle(live, cfg, "界面改变")
        data = details(latest)
        if save(folder, item, data, latest):
            seen[item] = data
    idle(live, cfg, "已补充可见说明")
