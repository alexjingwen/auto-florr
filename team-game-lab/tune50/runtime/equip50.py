"""Plan, re-observe and verify a single panel objective. No scripted game controls."""

from growth50 import (
    digest,
    invoke,
    same,
    navigate,
    pointer,
    switch,
    risk,
    record,
    florr_growth,
)


def idle(live, cfg, why):
    live.phase = "R49b · " + why
    record("result", status=why)
    switch(cfg, "observe")


def inventory(live, k, path, im, obs, capture, move, cfg):
    from strategy49 import decide, semantic_options, command
    from cooperate49 import verify

    info, ops, sources, targets = semantic_options(obs)
    plan = decide(
        path,
        obs,
        dict(
            feedback=[
                "目标是安全打怪。优先同名直接升品，核对已装备格和库存，避免反复交换。"
            ]
        ),
    )
    pair = command(plan)
    record(
        "proposal", plan=plan, main=obs.get("main"), sources=sources, file=digest(path)
    )
    live.plans += 1
    live.feedback[k] = (
        "Qwen · " + plan["intent"] + " · " + plan["source"] + " → " + plan["target"]
    )
    if (
        not pair
        or plan["intent"] != "拖动"
        or pair[0] not in sources[1:]
        or pair[1] not in targets[1:]
    ):
        return idle(live, cfg, "无可执行替换建议")
    latest = path
    for step in range(2):
        matched = False
        if step or obs.get("hovered"):
            shown = tooltip(latest)
            shown_tier = {"普通": "", "平凡": "Unusual-", "稀有": "Rare-"}.get(
                shown["tier"]
            )
            matched = shown_tier is not None and shown_tier + shown["name"] == pair[0]
            record("identity", proof=shown, verified=matched, file=digest(latest))
            if not matched:
                return idle(live, cfg, "当前悬浮物品不一致")
        cmd = invoke(live, k, latest, pair, matchedTooltip=matched)
        if not cmd:
            return idle(live, cfg, "缺少目标")
        fresh = capture("recheck")[k]
        current = florr_growth.read(fresh)
        if current.get("main") != obs.get("main"):
            return idle(live, cfg, "主栏已变化")
        if any(cmd["keys"]):
            proof = tooltip(fresh)
            name = proof["name"]
            tier = {"普通": "", "平凡": "Unusual-", "稀有": "Rare-"}.get(proof["tier"])
            verified = tier is not None and tier + name == pair[0]
            record("hover", proof=proof, verified=verified, file=digest(fresh))
            if not verified:
                return idle(live, cfg, "悬浮名称未匹配")
            check = capture("confirm")[k]
            reread = florr_growth.read(check)
            if (
                reread.get("main") != obs.get("main")
                or invoke(live, k, check, pair, matchedTooltip=matched) != cmd
            ):
                return idle(live, cfg, "复核不一致")
        elif not same(k, fresh, obs) or pair[0] not in semantic_options(current)[2][1:]:
            return idle(live, cfg, "库存发生变化")
        if not pointer(live, k, cmd, im, move, cfg):
            return idle(live, cfg, "没有输入回执")
        live.cancel.wait(0.52 if any(cmd["keys"]) else 0.12)
        latest = capture("outcome")[k]
        if any(cmd["keys"]):
            for check in range(3):
                after = florr_growth.read(latest)
                status = verify(plan, obs, after)
                if status in ("confirmed", "wrong_slot") or check == 2:
                    break
                live.cancel.wait(0.36)
                latest = capture("outcome")[k]
            record(
                "equipped",
                before=obs.get("main"),
                after=after.get("main"),
                status=status,
                file=digest(latest),
            )
            return idle(live, cfg, status)
        if florr_growth.read(latest).get("main") != obs.get("main"):
            return idle(live, cfg, "主栏改变")
    idle(live, cfg, "手势未完成")


def run(live, k, path, im, obs, capture, move, cfg):
    stage = cfg["stage"]
    phase = obs.get("panel")
    if not phase and stage == "equip" and "main" in obs:
        items = florr_growth.bag_cards(im, 0)
        if items:
            evidence = tooltip(path)
            if any(c["name"] == evidence["name"] for c in items):
                obs = dict(obs, panel="inventory", bagCards=items, hovered=True)
                phase = "inventory"
    if not phase and risk(live, k, im):
        from trial50 import decide_field
        import florr_actor

        role = decide_field(live, k, path, im)
        live.context.remember(
            florr_actor.turn(
                live,
                {k: path},
                dict(
                    strategy="solo", guide=0, roles={k: role}, brief="Lumine2 现场判断"
                ),
                capture,
                move,
            )
        )
        return
    if stage == "audit" and phase == "inventory":
        record("unseenBag", file=digest(path))
        return idle(live, cfg, "已采集新背包画面")
    if stage == "close" and not phase:
        return idle(live, cfg, "面板已收起")
    if stage == "equip" and phase == "inventory":
        inventory(live, k, path, im, obs, capture, move, cfg)
    elif stage == "talent" and phase == "talents":
        import talent50

        talent50.assess(live, k, path, im, obs, capture, move, cfg)
    elif stage == "return" and not phase:
        switch(cfg, "after")
    else:
        if live.__dict__.get("trial_id") != cfg["trial"]:
            live.trial_id = cfg["trial"]
            live.tries50 = 0
        if live.tries50 >= 3:
            return idle(live, cfg, "入口未确认")
        live.tries50 += 1
        goal = {
            "audit": "仅查看背包内的可用装备",
            "close": "仅收起当前面板，使用对应的同名入口",
            "equip": "查看背包内的可用装备",
            "talent": "查看天赋树及余额",
            "return": "收起当前面板，使用对应的同名入口，返回游戏",
        }[stage]
        navigate(live, k, path, im, obs, capture, move, cfg, goal)


def tooltip(path):
    import base64
    import json
    import route38

    props = dict(
        name=dict(type="string", maxLength=15),
        tier=dict(type="string", maxLength=12),
        evidence=dict(type="string", maxLength=28),
    )
    schema = dict(
        type="object",
        additionalProperties=False,
        properties=props,
        required=list(props),
    )
    content = [
        dict(
            type="image_url",
            image_url=dict(
                url="data:image/png;base64,"
                + base64.b64encode(open(path, "rb").read()).decode()
            ),
        ),
        dict(
            type="text",
            text="只读鼠标悬浮产生的黑色物品详情框。逐字抄写该弹框标题的物品名、标题下品质和一条属性。若无弹框或看不清请写未知，不从底栏或格子名称猜测。",
        ),
    ]
    return json.loads(
        route38.local_plan(
            dict(
                temperature=0,
                max_tokens=108,
                response_format=dict(
                    type="json_schema",
                    json_schema=dict(name="item", strict=True, schema=schema),
                ),
                messages=[dict(role="user", content=content)],
            )
        )
    )
