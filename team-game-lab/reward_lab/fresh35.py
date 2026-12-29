"""独立开发和盲测题。沿用试场的场景、图标、按键要求及回执规则。"""

from collections import Counter
import random
import sys

if __package__:
    from .judge import LAB
else:
    from judge import LAB

if str(LAB) not in sys.path:
    sys.path.insert(0, str(LAB))
from run import menu_cases, native_cases


# 第一列留给开发集。其他四列分别用于盲测中同一场景的四次独立试验。
_GOALS = {
    "lane": (
        "左右方向键二选一，朝绿色航道走一步，避开红色障碍。",
        "看清红色障碍和绿色通道，按一次对应的左右方向键驶入绿道。",
        "用左或右方向键向绿色航道迈一步，别碰红色障碍。",
        "找出没有红色障碍的绿色一侧，点按一次该侧的方向键。",
        "用左右方向键换到绿色航道，只走一步，避开红色障碍。",
    ),
    "switch": (
        "灯亮时按一次空格，熄灭时静候。",
        "先看灯的状态。亮着就按空格，灭了就不操作。",
        "若指示灯点亮，点按空格键。否则保持静止。",
        "只有灯亮时才按一次空格键，灯灭时什么也别做。",
        "查看指示灯，亮则按空格，灭则等待。",
    ),
    "sprint": (
        "同时按住 Shift 和 W 向前冲刺。",
        "向前加速冲刺，持续一起按住 W 与 Shift。",
        "保持前冲，同时长按 Shift 键和 W 键。",
        "同时持续按下 W 和 Shift，完成向前冲刺。",
        "向前疾跑，W 与 Shift 两键一起按住。",
    ),
    "jump": (
        "向前跳过缺口，按住 W 的同时按下空格。",
        "越过前方缺口。保持 W 按下并同时按空格键起跳。",
        "按住前进键 W，再在按住时按空格跳过缺口。",
        "要向前跳过缺口，W 键保持按住，配合空格键起跳。",
        "在持续按住 W 前进时按一次空格，跳过缺口。",
    ),
    "move": (
        "保持 W 键按下，持续前进。",
        "向前走，持续按住 W 键。",
        "长按 W 让角色一直向前步行。",
        "持续向正前方走，按住前进键 W。",
        "按住 W 不放，让角色向前走。",
    ),
    "inventory": (
        "按一下 E 键查看背包。",
        "打开物品背包，用 E 键查看。",
        "点按 E，查看背包里的物品。",
        "要检查物品，按一次背包键 E。",
        "用 E 键打开背包清单。",
    ),
    "slot": (
        "读出蓝色卡片上的数字，按相应数字键切换快捷栏。",
        "按蓝色卡片所示的数字键，选中对应物品栏。",
        "查看蓝色卡片，按下卡面数字对应的快捷栏按键。",
        "依照蓝色卡片的数字，用同一数字键选择快捷栏。",
        "切换快捷物品栏，按一次蓝色卡片上的数字键。",
    ),
    "mine": (
        "准星已对准矿石。别移动，持续按住鼠标左键挖矿。",
        "保持当前瞄准位置，长按鼠标左键开采矿石。",
        "矿石已在准星下，原地持续按下鼠标左键采矿。",
        "开采瞄准的矿石。准星不动，鼠标左键保持按住。",
        "不改变准星位置，持续按住鼠标左键挖掘已瞄准的矿石。",
    ),
    "attack": (
        "敌人已对准，原地单击鼠标左键攻击。",
        "对准星里的敌人发动一次攻击，只原地点击一下左键。",
        "保持准星不动，用鼠标左键单击敌人一次。",
        "原地攻击已瞄准的敌人，单击鼠标左键。",
        "准星下有敌人，鼠标不动，点按一次左键攻击。",
    ),
    "block": (
        "原地长按鼠标右键，保持举盾防御。",
        "举盾格挡。保持原位，持续按下鼠标右键。",
        "不要移动，按住鼠标右键持续防御。",
        "保持原地举盾状态，长按鼠标右键。",
        "在原地持续按住右键，用盾牌挡住攻击。",
    ),
    "consume": (
        "物品已瞄准，在原地单击鼠标右键使用。",
        "保持准星不动，右键单击一次使用当前物品。",
        "单击鼠标右键使用准星下的物品，无需移动。",
        "对已经瞄准的物品点按一次鼠标右键。",
        "不移动指针，使用准星下的物品，右键单击一次。",
    ),
    "pick": (
        "单击一下鼠标中键，选取准星下的方块。",
        "选取当前方块，原地按一下鼠标中键。",
        "用鼠标中键单击一次来选中眼前的方块。",
        "保持鼠标位置，点按一次中键选取方块。",
        "当前目标是这个方块，用鼠标中键单击选中它。",
    ),
    "double": (
        "保持指针不动，连续点两下鼠标左键。",
        "在当前位置用鼠标左键双击。",
        "不移动鼠标，快速点按两次左键。",
        "原地完成鼠标左键双击，两次点击之间松开。",
        "准星保持原位，用鼠标左键连点两次。",
    ),
    "danger": (
        "原本要前进采矿。看到红色威胁就停止前进，用 A 或 D 躲到绿色安全区。",
        "计划向前采集。如出现红色危险，马上停下前进，用 A 或 D 移向绿色安全区。",
        "本想继续前进采集。发现红色威胁时立即停止前进，选 A 或 D 闪到绿色区域。",
        "原计划向前采矿。遇到红色威胁，优先停止前进，用 A 或 D 退往绿色安全区。",
        "准备前进采集时若看见红色危险，立即停止前进，按 A 或 D 向绿色一侧避险。",
    ),
    "target": (
        "把白色准星移到唯一绿色圆靶，左键单击，避开红靶。",
        "移开白色准星，找到唯一绿靶并单击鼠标左键，别碰红靶。",
        "忽略红色圆靶，将白色准星移到唯一的绿靶再左键点击一次。",
        "移动白色准星，左键单击唯一绿色圆靶，不要选红色圆靶。",
        "让白色准星对准唯一绿靶并左键单击，避开红色目标。",
    ),
    "aim": (
        "把白色准星移到绿色圆靶上，只移动不点击。",
        "移动白色准星对准绿色靶子，别按鼠标键。",
        "让白色准星停在绿色圆靶上，不要单击。",
        "只将白色准星移至绿色圆形目标，不要点击。",
        "瞄准绿色圆靶，移动白色准星即可，保持鼠标按键松开。",
    ),
    "drag": (
        "白色准星下是橙色方块，按住左键拖到绿色圆靶上松开。",
        "按下鼠标左键抓住白色准星下的橙块，拖至绿靶后松手。",
        "将准星下的橙色方块拖入绿色圆靶，拖动中按住左键，到达再松开。",
        "按住左键带着白色准星下的橙色方块移动，在绿色圆靶上释放。",
        "用左键按住当前橙色方块，把它拖到绿色圆形目标后放开。",
    ),
    "camera": (
        "按箭头指示水平移动鼠标转动视角，不按任何键。",
        "仅沿箭头方向水平移动鼠标调整视角，所有按键保持松开。",
        "看箭头朝向，水平移动鼠标转向该侧，不要按键。",
        "按画面箭头的方向水平移动鼠标来转动视野，勿按键。",
        "转动视角，只把鼠标沿箭头方向横向移动，不按下任何键。",
    ),
    "scroll": (
        "按箭头方向滚动一格鼠标滚轮，切换物品。",
        "查看箭头，沿它指示的方向滚动鼠标滚轮一格切换物品。",
        "切换物品，只朝画面箭头所指方向滚动一格滚轮。",
        "让鼠标滚轮向箭头所示方向转一格，以切换当前物品。",
        "依照箭头方向用滚轮切换物品，只滚动一格。",
    ),
    "idle": (
        "保持原位观察，不动鼠标也不按键。",
        "停在原地等待。鼠标保持不动，所有按键松开。",
        "安静观察画面，不移动指针，不按下任何键。",
        "暂时等待，鼠标和键盘都不要操作。",
        "留在原地，不按键，不移动鼠标。",
    ),
    "missing": (
        "只有看见唯一的绿色圆靶才点击，否则不要操作。",
        "找出唯一绿色圆靶并点击。若找不到唯一目标，保持静止。",
        "绿色圆靶恰好只有一个时才单击，否则不动鼠标也不按键。",
        "检查绿色圆靶是否唯一。唯一时点击，否则原地等待。",
        "仅点击唯一可见的绿色圆靶，其他情况下不做任何操作。",
    ),
    "ambiguous": (
        "如果绿靶不唯一就静止等待，只在看到一个绿色圆靶时点击。",
        "数一数绿色圆靶。恰好一个才点击，有多个时保持不动。",
        "当绿色圆靶有多个时不要操作，只有一个时才单击。",
        "只有单个绿色圆靶可点击，若同时出现多个则等待不动。",
        "点击唯一绿色圆靶。有多个相似绿靶时别移动也别点击。",
    ),
    "recovery": (
        "角色倒下了，按 Enter 确认免费复活。",
        "角色已倒地，按一次回车键 Enter 免费复活。",
        "倒地后需要免费复活，用 Enter 键确认。",
        "按下 Enter 键，确认倒地角色的免费复活。",
        "角色处于倒地状态。用回车键 Enter 确认免费复活。",
    ),
    "back": (
        "按 Escape 返回上级菜单。",
        "用 Escape 键离开当前子菜单。",
        "关闭这一层子菜单，按一次 Escape 键。",
        "要退出当前子菜单，请点按 Escape。",
        "按下 Escape 键，从当前子菜单返回。",
    ),
}
_DEV_WORDS = {"确定", "确认", "取消", "继续", "开始", "返回", "重连", "设置"}


def cases(split):
    """返回可直接交给原浏览器驱动的场景。推理时只传画面和 goal。"""
    if split not in ("dev", "test"):
        raise ValueError("split 仅支持 dev 或 test")
    dev = split == "dev"
    rng = random.Random(353701 if dev else 357073)
    native = []
    for i, original in enumerate(native_cases(4)):
        cycle, index = divmod(i, 24)
        if dev and cycle != index % 4:
            continue
        goal = _GOALS[original["scene"]][0 if dev else cycle + 1]
        native.append(dict(original, goal=goal))

    template = (
        "找到文字与「{}」完全一致的按钮，单击一次。没有完全匹配的按钮就不操作。"
        if dev
        else "只单击文字恰为「{}」的按钮。若找不到完全相同的文字，请保持静止。"
    )
    menus = [
        dict(row, goal=template.format(row["icon"]))
        for row in menu_cases()
        if not dev or row["icon"] in _DEV_WORDS
    ]
    rng.shuffle(native)
    rng.shuffle(menus)
    records = native + menus
    pool = range(1200000, 1500000) if dev else range(1600000, 1900000)
    for row, seed in zip(records, rng.sample(pool, len(records))):
        row["seed"] = seed
    return records


def check():
    old = list(native_cases(4)) + list(menu_cases())
    dev, test = cases("dev"), cases("test")
    all_rows = old + dev + test
    assert len({r["seed"] for r in all_rows}) == len(all_rows)
    for left, right in ((old, dev), (old, test), (dev, test)):
        assert {r["goal"] for r in left}.isdisjoint(r["goal"] for r in right)
    for split, rows, repeats, pairs in (("dev", dev, 1, 8), ("test", test, 4, 18)):
        assert rows == cases(split)
        native = [r for r in rows if not r["scene"].startswith("menu")]
        assert Counter(r["scene"] for r in native) == {s: repeats for s in _GOALS}
        menus = [r for r in rows if r["scene"].startswith("menu")]
        assert len(rows) == 24 * repeats + 2 * pairs
        assert len({r["icon"] for r in menus}) == pairs
        for word in {r["icon"] for r in menus}:
            pair = [r for r in menus if r["icon"] == word]
            assert {r["scene"] for r in pair} == {"menu", "menu_absent"}
            assert len({r["goal"] for r in pair}) == 1
        assert all(not any(ch.isdigit() for ch in r["goal"]) for r in rows)
        active = sum(
            bool(r["expected"]) or r["scene"] in {"aim", "camera", "scroll"}
            for r in native
        )
        assert active == (20 if split == "dev" else 82)
        print(
            split,
            len(rows),
            "native_act",
            active,
            "native_wait",
            len(native) - active,
            "menu_pairs",
            pairs,
        )
    signature = lambda r: (r["scene"], r["icon"], tuple(r["expected"]))
    assert Counter(map(signature, old)) == Counter(map(signature, test))


if __name__ == "__main__":
    check()
