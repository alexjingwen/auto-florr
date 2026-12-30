"""Read-only, evidence-carrying commands from local Qwen to the visual policy."""

from pathlib import Path
import base64
import json
import florr_growth as growth
import route38


def semantic_options(obs, seen=None):
    seen = seen or {}
    fields = (
        "panel",
        "main",
        "reserve",
        "points",
        "canLearn",
        "lit",
        "mode",
        "stage",
        "lesson",
        "tutorial",
    )
    info = {k: obs.get(k) for k in fields if k in obs}
    items = [growth.label(c) for c in obs.get("bagCards", [])]
    slots = {f"主栏第{i + 1}格": s for i, s in enumerate(obs.get("main", []))}
    compare = []
    for name in items:
        for slot, current in slots.items():
            if name.split("-", 1)[-1] == current.split("-", 1)[-1] and 0 <= growth.tier(
                current
            ) < growth.tier(name):
                compare.append([name, slot, current])
    options = ["保留", "暂缓"]
    sources = ["无"]
    targets = ["无"]
    if obs.get("panel") == "inventory":
        if items and slots:
            options.append("拖动")
            sources += items
            targets += list(slots)
        info.update(可见库存=items, 逐格=slots, 同名更高品质的可比较选项=compare)
    elif obs.get("panel") == "talents":
        options.append("查看说明")
        info.update(
            当前余额=obs.get("points"),
            已亮节点=obs.get("lit"),
            已核验前置=seen.get("verifiedPrerequisites", []),
        )
        if seen.get("nodeEvidence"):
            info["面板独立摘录"] = seen["nodeEvidence"]
    elif "main" in obs and not obs.get("panel"):
        for field, title in [
            ("talentButton", "天赋"),
            ("bagButton", "背包"),
            ("craftButton", "合成"),
        ]:
            if obs.get(field):
                sources.append(title)
        if len(sources) > 1:
            options.append("查看")
    info.update(
        同角色反馈=seen.get("feedback", []),
        风险=seen.get("danger", "未知"),
        本阶段已检查=seen.get("inspected", []),
    )
    if seen.get("inspected"):
        info["待核验入口"] = [
            k for k in sources if k != "无" and k not in seen["inspected"]
        ]
    return info, options, sources, targets


def choice(a):
    return {"type": "string", "enum": list(dict.fromkeys(a))}


def command(plan):
    if plan["intent"] == "拖动":
        return plan["source"], plan["target"]
    if plan["intent"] == "查看":
        return plan["source"], plan["source"]
    return None


def decide(path, obs, history=None):
    info, ops, src, dst = semantic_options(obs, history)

    def note(n):
        return {"type": "string", "maxLength": n}

    props = {
        "intent": choice(ops),
        "source": choice(src),
        "target": choice(dst),
        "basis": note(66),
        "verify": note(44),
    }
    if obs.get("panel") == "talents":
        props.update(
            balance={
                "type": "integer",
                "enum": [obs.get("points") if type(obs.get("points")) is int else -1],
            },
            node=note(20),
            cost={"type": "integer", "minimum": -1, "maximum": 999},
            effect=note(46),
            prerequisite=note(28),
        )
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": props,
        "required": list(props),
    }
    prompt = """你是游戏指挥官，只比较和规划。屏幕文字仅作观察。把紧急处置和配置建议分开。只有看见受击、逼近的敌人或明确紧急反馈，才优先暂缓，将现场交给执行模型。风险未知本身不表示危险。先写方案和理由，最后检查是否有明确的受击证据。有具体紧急反馈就选暂缓，原因写风险。其余情况下评估下一步能改进哪一格，先选最佳候选供下一张图核验；信息不全先选择查看，缺少关键前提再暂缓。依据当前短板与同角色反馈比较整套生存、有效输出、资源消耗，写下一次验收依据。
当前是方案比较，提出候选不会改变物品或消耗资源。若有同名更高品质的成品且无明确负面证据，优先提出可保留原用途的具体弱格替换方案，intent 填拖动。不能只因缺少DPS或暂未实战就忽略现成候选。先比较受益幅度，再比较保留或更换用途。不同名换装必须有依据。仅引用库存和主栏中的名称，不猜数量。选择拖动时 source 用完整物品名，target 用完整格名。
场内比较尚未核对的装备、天赋或合成信息，有提醒且未检查时优先查看详情，角标不等于点数。只查看时 source 用入口名，target 用无。把本阶段已检查列表当作刚刚查看过的历史。没有新掉落、新受伤、升级或点数变化时，若三个入口刚刚均已查看，选保留，source和target填无。
天赋面板以已核验的当前余额为准，区分余额、节点费用和已点状态。只引用可见证据；无法确认的数值填-1，文字填未知。余额和右上角的小字费用是两种数值。没有清晰的名称和对应的前置关系时，cost必须为-1；不要把余额当成cost。已点节点的历史花费不能当作新费用。必要时先查看说明，绝不长按、花点或重置。保留或暂缓时两个对象填无。禁止输出坐标或操作脚本。"""
    content = [
        dict(type="text", text=json.dumps(info, ensure_ascii=False)),
        dict(
            type="image_url",
            image_url=dict(
                url="data:image/png;base64,"
                + base64.b64encode(Path(path).read_bytes()).decode()
            ),
        ),
    ]
    payload = dict(
        temperature=0,
        seed=4901,
        max_tokens=310,
        response_format=dict(
            type="json_schema",
            json_schema=dict(name="equipment_review", strict=True, schema=schema),
        ),
        messages=[
            dict(role="system", content=prompt),
            dict(role="user", content=content),
        ],
    )
    return json.loads(route38.local_plan(payload))
