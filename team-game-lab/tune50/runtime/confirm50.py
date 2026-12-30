"""One reviewed gesture and one receipt, never retry a spend."""

import cv2
import florr_status
import florr_growth
from node50 import ask, note, number, choice
from reference50 import serialize
from growth50 import digest, record, invoke, pointer
from equip50 import idle


def inspect(im):
    return ask(
        [im],
        """只读天赋面板，按当前界面抄录可用天赋点总数、花朵生命值数值、悬浮提示标题、效果和解锁或取消的原文。提示要求学习、升级或解锁均为可学习，提示可取消才代表已学习。读取余额旁的数值变动预览的绝对值作为费用，未知填-1。禁止重置、购买。没有提示或不清楚填未知，未知数字填-1。""",
        dict(
            balance=number(),
            hp=number(),
            title=note(),
            effect=note(58),
            hint=note(30),
            cost=number(),
            state=choice("可学习", "已学习", "未知"),
        ),
    )


def check(a, d, b):
    return (
        a["balance"] == d["balance"] == b["balance"]
        and 0 < a["cost"] == d["cost"] <= d["balance"]
        and d["title"] == b["title"]
        and d["title"] not in ("", "未知")
        and d["decision"] == "学习"
        and d["state"] == "未学习"
        and d["connected"] == d["same"] == "是"
        and b["state"] == "可学习"
        and b["cost"] == a["cost"]
        and all(
            any(y in x for y in ("解锁", "学习", "升级"))
            and not any(y in x for y in ("取消", "重置", "购买"))
            for x in (d["hint"], b["hint"])
        )
    )


def apply(live, k, fresh, tile, intention, data, capture, move, cfg):
    latest = capture("recheck")[k]
    before = inspect(cv2.imread(latest))
    record("nodeReview", proof=before, file=digest(latest))
    if not check(intention, data, before) or data["cost"] > cfg.get(
        "maxTalentCost", intention["balance"]
    ):
        return idle(live, cfg, "等待独立读屏一致")
    latest = capture("recheck")[k]
    if (
        florr_status.classify(str(latest)) != "playing"
        or florr_growth.read(latest).get("panel") != "talents"
    ):
        return idle(live, cfg, "界面已变化")
    cmd = invoke(live, k, latest, ("对象", "学习"), reference=serialize(tile))
    if (
        not cmd
        or cmd["dx"]
        or cmd["dy"]
        or not all(row == ["LB"] for row in cmd["keys"])
    ):
        return idle(live, cfg, "学习动作未确认")
    from pathlib import Path

    with (Path(cfg["dir"]) / ("attempt-" + cfg["trial"])).open("x") as out:
        out.write(digest(latest))
    sent = pointer(
        live,
        k,
        dict(cmd, clickOnly=True, florrTalentHold=True),
        cv2.imread(latest),
        move,
        cfg,
    )
    live.cancel.wait(0.84)
    final = capture("outcome")[k]
    after = inspect(cv2.imread(final))
    ok = (
        sent
        and before["balance"] - after["balance"] == data["cost"]
        and after["title"] == before["title"]
        and after["state"] == "已学习"
    )
    record(
        "talentApplied",
        sent=sent,
        confirmed=ok,
        before=before,
        after=after,
        cost=data["cost"],
        file=digest(final),
    )
    idle(live, cfg, "已确认天赋点数和状态" if ok else "天赋提交结果待核对")
