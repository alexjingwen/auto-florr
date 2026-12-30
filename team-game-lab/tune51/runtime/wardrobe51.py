"""One visually grounded investigation. Hover only, no clicks until a separate reviewed proposal."""

from pathlib import Path
import cv2
import json
import florr_growth
import florr_status
from growth50 import digest, invoke, pointer, record, risk
from equip50 import idle
from coach51 import survey, details, observed


def read_notes(folder):
    file = folder / "evidence.jsonl"
    return (
        [json.loads(x) for x in file.read_text().splitlines()] if file.exists() else []
    )


def match(item, entry):
    level = {
        "普通": "",
        "罕见": "Unusual-",
        "稀有": "Rare-",
        "史诗": "Epic-",
        "传说": "Legendary-",
    }.get(entry.get("tier"))
    return level is not None and level + entry["name"] == item


def probe(live, k, path, im, obs, capture, move, cfg):
    folder = Path(cfg["dir"])
    if obs.get("panel") != "inventory":
        return idle(live, cfg, "等待打开背包")
    history = json.loads((folder / "observations.json").read_text())
    old = read_notes(folder)
    seen = {a["item"] for a in old if a["verified"]}
    history.append(
        dict(
            已读取=sorted(seen),
            调查要求="仅挑还未读的品种。覆盖背包中不同的最高品阶成品。",
        )
    )
    plan = survey(path, obs, history)
    record("survey", plan=plan, file=digest(path))
    if not plan:
        return idle(live, cfg, "无可调查物品")
    live.plans += 1
    _, available, _ = observed(obs)
    for item in dict.fromkeys(plan["inspect"]):
        if live.cancel.is_set():
            return
        if item not in available or item in seen:
            continue
        cur = capture("recheck")[k]
        current = florr_growth.read(cur)
        if (
            florr_status.classify(str(cur)) != "playing"
            or current.get("main") != obs.get("main")
            or risk(live, k, cv2.imread(cur))
        ):
            return idle(live, cfg, "场景或风险变化")
        live.feedback[k] = "Qwen · 查阅物品说明 · " + item
        cmd = invoke(live, k, cur, [item, plan["weakest"]])
        if not cmd:
            continue
        if not any(cmd["keys"]):
            if not pointer(live, k, cmd, cv2.imread(cur), move, cfg):
                continue
            live.cancel.wait(0.4)
        latest = capture("hover")[k]
        if florr_status.classify(str(latest)) != "playing":
            return idle(live, cfg, "界面改变")
        data = details(latest)
        entry = dict(
            item=item, data=data, verified=match(item, data), file=digest(latest)
        )
        with (folder / "evidence.jsonl").open("a") as f:
            print(json.dumps(entry, ensure_ascii=False), file=f)
        record("examine", **entry)
    idle(live, cfg, "已完成物品说明核验")


def run(live, k, path, im, obs, capture, move, cfg):
    if cfg.get("applyPlan"):
        from execute51 import update

        return update(live, k, path, im, obs, capture, move, cfg)
    return probe(live, k, path, im, obs, capture, move, cfg)
