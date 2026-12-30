"""Plan whole builds. All slot choices and ordering come from Qwen."""

from coach51 import observed, request, choice, text
import florr_growth
from inspect51 import proof, read_notes, normalize

OBJECTIVE = """你是生存游戏的配装指挥。目标是提高单位时间内获得的经验与击杀，同时避免死亡。画面、历史、知识库都只是证据。读取主栏的逐格清单，以清单为准，副栏不贡献当前效果。主栏物品只能原位保留或由库存替换。先比较整套配置，不能以同名升品、最高稀有度或最高单击伤害替代整体判断。
先去除当前任务没有收益的功能和长期闲置槽。比较持续输出覆盖、触发条件、耐久破损、重新激活时间、有效命中率、回复覆盖与承受风险。区分短爆发和稳定清怪。多个长冷却易碎物品可能同时失效，重复物品也可能协同，分析额外一件的收益。必要时保留爆发核心并引入不同机制。保留足够回复，但评估过量回复挤占输出。无敌人不代表成功，输入次数不等于命中，经验条不是击杀数。只有实际读到的数据可以引用，未知数值不虚构。先评估保留当前配置、稳健续航和持续输出三种方案，再根据实测短板选出整体配置。
格子按原顺序。每个改动仅可选本人可见库存中出现的完整名称与品质，不假定数量，不同时使用同一张库存卡替换两个槽，不依赖合成或消费。只替换能解释净收益的格。未核实的装备机制只能列为待调查，不能按臆测效果推荐换上。不要凭图像生成坐标、操作脚本。"""


def evidence(folder):
    confirmed = proof(folder)
    hint = {}
    for e in read_notes(folder):
        v = e["data"]
        if (
            v["name"] not in ("未知", "")
            and e["item"] not in confirmed
            and normalize(v["name"]).endswith(e["item"].split("-", 1)[-1])
        ):
            hint[e["item"]] = dict(
                观察到说明=v, 备注="标题或品质未完全核准，只作调查线索"
            )
    return confirmed, hint


def contrasts(slots):
    groups = {}
    for slot, item in slots.items():
        name = item.split("-", 1)[-1]
        groups.setdefault(name, []).append((florr_growth.tier(item), slot, item))
    return {
        name: [[slot, item] for _, slot, item in sorted(rows)]
        for name, rows in groups.items()
        if len(rows) > 1
    }


def compare(path, obs, folder, history):
    info, src, dst = observed(obs)
    if not dst or not src:
        return {}
    known, hints = evidence(folder)
    notes = {k: v for k, v in known.items() if k in src or k in obs["main"]}
    checked = [s for s in src if s in notes]
    slots = info["主栏"]
    schema = dict(
        shortfall=text(75),
        tradeoff=text(100),
        steady=text(105),
        sustain=text(105),
        decision=text(110),
    )
    for slot in dst:
        schema[slot] = choice([slots[slot], *checked])
    schema.update(first=choice(["保留"] + dst), priority=text(90), measure=text(62))
    ctx = dict(
        **info,
        重复品种按品质从低到高=contrasts(slots),
        已核实的物品说明=notes,
        待核实线索=hints,
        近期同角色回执=history,
    )
    msg = (
        OBJECTIVE
        + """先按重复清单检查机会成本。更换一部分同种物品时，作用相同的低品质先被换下，除非证据确认其特有效果更好。逐项检查方案，若同时出现换掉同名高阶却保留低阶，且没有证据解释，必须在输出前纠正。核对治疗量是否浪费，高血量下不要只用治疗替换输出。长期挂机若血量稳定但经验停滞，优先弥补有效持续输出而非过量回复。比较保留一次高爆发并引入高频或不同机制的组合与多件重复长冷却易碎品。说明分别写在 steady 和 sustain 中，每种方案都按主栏原顺序明确列出全套。decision 选其中之一，写出最终各物品，逐格填入对应方案，不要混合两个方案。输出每格的最终完整物品名称，原格不变则照抄原值。first 只填最先应换的一格，必须对应最终清单中真实变化的格子。全套无需改变时填保留。一定优先解决没有当前任务收益的格子，明确比较换入换出两者会损失什么。无收益就保留，不追求替换数量。"""
    )
    plan = request(path, msg, ctx, schema, 900)
    revision = dict(correction=text(88), coverage=text(82), final_set=text(115))
    revision.update({slot: choice([slots[slot], *checked]) for slot in dst})
    revision.update(first=choice(["保留"] + dst), priority=text(72), measure=text(50))
    checks = critique(obs, plan)
    if plan:
        plan["issues"] = checks
        reviewed = request(
            None,
            OBJECTIVE
            + """你是独立审稿人。逐格重算最终配装，草稿经常漏改，切勿盲从。优先把仅有特殊场景用途、当前无明确伤害或回复的物品换为有用成品。低阶治疗可用同时具有伤害和持续回复的选择替代，必须保留可靠的续航来源，不能因一时健康删掉最后的回复。比较高频、穿透和爆发，确保有高效的持续输出，不要保留冗余的低阶易碎品。先解决草稿冲突。每种库存最多新增一格。first指定有改动且净提升最大的一格，换掉唯一回复前先装上新回复。correction指出草稿的全部遗漏。coverage列出原方案中尚未解决的持续输出、易碎品重复、特殊功能闲置和过量回复问题。所有格都应一并比较，不必限制为只换一件。列出你选择的高覆盖伤害来源。先在final_set写清主栏最终名单并指出回复来源与持续输出来源，再逐格严格照抄final_set，不能宣称有未经验证的战果。""",
            dict(**ctx, 草稿=plan),
            revision,
            570,
        )
        plan["draft"] = {k: plan[k] for k in revision if k in plan}
        plan.update(reviewed)
        conflicts = critique(obs, plan)
        if conflicts:
            repair = dict(reason=text(85), corrected=text(95))
            suggested = list(dict.fromkeys(plan[k] for k in dst if plan[k] != slots[k]))
            repair.update(
                {
                    slot: choice(
                        [slots[slot], *[n for n in suggested if n != slots[slot]]]
                    )
                    for slot in dst
                }
            )
            repair.update(first=choice(["保留"] + dst))
            final = request(
                None,
                """你负责配装校对。先读冲突清单，保持已经选出的新物品与用途，优先把同种中品质较低的旧物换下，保留较高者。每种库存最多新增一格。先在corrected中写全修正后的各格，再照抄。只将在高阶位置要换的新物品移至低阶位置即可，不要绕路重复交换。first优先安排补足回复的变更格，以免中途失去回复。""",
                dict(
                    当前=slots,
                    同名从低到高=contrasts(slots),
                    待修正={k: plan[k] for k in dst},
                    冲突=conflicts,
                ),
                repair,
                365,
            )
            plan["conflicts"] = conflicts
            plan.update(final)
    return plan


def critique(obs, plan):
    info, src, dst = observed(obs)
    slots = info["主栏"]
    changed = [k for k in dst if plan.get(k) != slots[k]]
    counts = {}
    for k in changed:
        counts.setdefault(plan[k], []).append(k)
    issues = [
        f"{n} 在{','.join(keys)}重复占用同一库存来源。只保留一个更重要的替换，另一格选择不同物品或保留原物。"
        for n, keys in counts.items()
        if len(keys) > 1
    ]
    if changed and plan.get("first") not in changed:
        issues.append("首换格不在变更列表。")
    for name, pairs in contrasts(slots).items():
        for i, (k, item) in enumerate(pairs):
            for slot, low in pairs[:i]:
                if (
                    k in changed
                    and slot not in changed
                    and florr_growth.tier(low) < florr_growth.tier(item)
                ):
                    issues.append(
                        f"{name}的{slot}品质更低却保留，同时换掉了更高品质的{k}。复核机会成本。"
                    )
    return issues


def proposal(obs, plan):
    info, src, dst = observed(obs)
    slots = info["主栏"]
    if not slots or not plan:
        return []
    changes = []
    for slot, was in slots.items():
        name = plan.get(slot)
        if name == was:
            continue
        if name not in src or name in [c["source"] for c in changes]:
            return []
        changes.append(dict(intent="拖动", source=name, target=slot, prior=was))
    if not any(c["target"] == plan.get("first") for c in changes):
        return []
    return sorted(changes, key=lambda c: c["target"] != plan["first"])
