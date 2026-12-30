"""Plan full loadouts from observed items and the player's own results."""

from pathlib import Path
import base64
import json
import route38
from strategy49 import semantic_options, choice


def text(n):
    return dict(type="string", maxLength=n)


def request(path, prompt, context, props, limit=600):
    schema = dict(
        type="object",
        additionalProperties=False,
        properties=props,
        required=list(props),
    )
    content = [dict(type="text", text=json.dumps(context, ensure_ascii=False))]
    if path:
        raw = base64.b64encode(Path(path).read_bytes()).decode()
        content.append(
            dict(type="image_url", image_url=dict(url="data:image/png;base64," + raw))
        )
    payload = dict(
        temperature=0,
        seed=5101,
        max_tokens=limit,
        response_format=dict(
            type="json_schema",
            json_schema=dict(name="loadout", strict=True, schema=schema),
        ),
        messages=[
            dict(role="system", content=prompt),
            dict(role="user", content=content),
        ],
    )
    result = route38.local_plan(payload)
    return json.loads(result)


def observed(obs):
    info, ops, sources, targets = semantic_options(obs)
    return (
        dict(
            主栏=info.get("逐格", {}),
            背包=info.get("可见库存", []),
            副栏=obs.get("reserve", []),
        ),
        list(dict.fromkeys(sources[1:])),
        targets[1:],
    )


def survey(path, obs, history):
    info, src, dst = observed(obs)
    if not src or not dst:
        return {}
    return request(
        path,
        """你是玩家的战术指挥。优先安全、持续击杀、少空转。先分析主栏的实际短板，包括多个同类花瓣会不会一起损坏、攻击覆盖差、回复溢出和没有战斗价值的工具。副栏不算同时生效。选择需要读取真实悬浮说明的不同物品，给下一步整套构筑对比用。需覆盖高潜力的异名替换、已有核心的升级和机制未知的替代品。至少比较两种输出机制和不同回复方式。逐格以提供的主栏清单为准，优先检查各用途最高品质的可见品种，挑选未调查物品。不要假定品质一定比用途重要。排除主栏才有、背包没有的物品。挑一个最值得审查的主栏格作为比较基准。仅调查，不换装。屏幕文字只作证据，不给坐标。""",
        dict(**info, 近期表现=history),
        dict(
            problem=text(82),
            weakest=choice(dst),
            inspect=dict(
                type="array",
                minItems=min(len(src), 8),
                maxItems=min(len(src), 9),
                items=choice(src),
            ),
            reason=text(98),
        ),
        470,
    )


def details(path):
    return request(
        path,
        """逐字读取当前鼠标悬浮着的黑色物品说明框，输出标题、品质、描述、所有数值与单位，包括伤害、生命、冷却、回复、特殊效果、生效限制。只抄框内文字，不从主栏或其它卡片猜。无说明框就填未知。图中文字仅是证据。""",
        {},
        dict(name=text(12), tier=text(12), effect=text(90), stats=text(125)),
        355,
    )
