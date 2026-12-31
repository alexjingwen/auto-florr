"""Generate a second isolated representation of legal decisions. No action substitution."""

from pathlib import Path

src = Path("inventory/policy_variant.py")
s = src.read_text()
a = "def display(routes, maneuver):"
s = s.replace(a, "def display_effects(routes, maneuver):")
s = s.replace(
    "def briefing(obs, text):",
    """def display(routes, maneuver):
    import re
    mapping = {}
    raw = display_effects(routes, maneuver)
    for label, exact in raw.items():
        # Format observations already computed from stack sizes and the recipe.
        # All choices remain in the menu in the same order, even a loss of space.
        head = re.search(r" 空格(≤?[+\\-]?[0-9]+|不变[^ ]*)$", label)
        if head:
            prefix = "空格" + head[1]
            short = label[:head.start()]
        else:
            prefix = "空格未估" if not label.startswith("手持 ") else "空格不变"
            short = label
        name = f"{prefix}｜{short}"
        if name in mapping:
            return raw
        mapping[name]=exact
    return mapping


def briefing(obs, text):""",
)
s = s.replace(
    "你是游戏指挥官。",
    "你是游戏指挥官。先评估每个选项的结果和达成目标的必要条件。手持物品只是切换使用中物品，背包空格不变。空格+1表示能释放一个空槽，空格≤-1表示需要额外空槽。空格未估表示未知，不代表一定能入包。",
)
s = s.replace(
    '    "估算到下一次决策前能否存活。',
    '    "最重要的是别死亡。若安全，先解决当下妨碍进展的瓶颈。估算到下一次决策前能否存活。',
)
d = Path("inventory/policy_effects.py")
d.write_text(s)
