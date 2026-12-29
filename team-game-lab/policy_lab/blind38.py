"""独立盲测题生成器。传入策略的内容只限当前图像和 goal。"""

from collections import Counter
import hashlib
import json
import random
import re

from lab36 import NOVEL
from run import menu_cases, native_cases


# 依赖图像选择的操作按状态配对，避免措辞提示操作方向或是否应该等待。
_TARGET = (
    "看清场上有几个绿靶。只有一个时将白色准星移到它上面，单击鼠标左键。其他情况不要操作。",
    "请用白色准星选中唯一的绿色圆靶，点一下左键。绿靶缺失或不止一个就停手。",
    "先找绿色圆靶，红色的不算。若恰好找到一个，移过去用鼠标左键单击，否则保持不动。",
    "只在能唯一确定绿靶时，把白色准星移到靶心并单击左键。其余情况原地等待，别动鼠标。",
)
_GOALS = {
    "lane": (
        "绿色那边能通行。点一下那一侧的方向键换道，避开红色路障。",
        "看绿色通道在哪一边，只按一次对应的左方向键或右方向键。",
    ),
    "switch": (
        "指示灯显示亮时敲一下空格键，显示灭时就先别动。",
        "看灯决定是否出发。灯亮按一次空格键，灯灭则不做操作。",
    ),
    "sprint": (
        "沿直路冲过去，同时按住 W 和 Shift 不松手。",
        "让角色跑起来，保持 Shift 和 W 一起按下。",
        "要一直向前冲，请把 W 键和 Shift 键同时按住。",
        "维持向前疾跑的状态，按住 Shift 的同时持续按住 W。",
    ),
    "jump": (
        "向前越过这道沟。按住 W，在前进时点一下空格键起跳。",
        "别停下脚步，W 键保持按下，同时敲空格键跳到对面。",
        "跨过前面的空隙，按着 W 键向前走，起跳按空格键，期间别松开 W。",
        "按住 W 向前跑动，在松开 W 之前按一次空格键跳过去。",
    ),
    "move": (
        "沿当前朝向往前走一段，全程按住 W 键。",
        "用 W 键让角色向前走，按下后先别松开。",
        "走直线前进。只需把 W 键一直按着。",
        "请继续往前走，保持按住 W 键就行。",
    ),
    "inventory": (
        "想看看包里还剩什么，点一下 E 键打开背包。",
        "敲一下 E 调出背包，先清点物资。",
        "请按 E 键一次，把背包界面调出来。",
        "先检查随身物品，轻按 E 键打开背包。",
    ),
    "slot": ("看蓝色卡片写的是几，按一下相同的数字键切换快捷栏。",),
    "mine": (
        "开始挖准星下的矿石。鼠标别动，左键一直按住。",
        "矿石已经瞄好了，不用调整方向，长按鼠标左键挖下去。",
        "就在这里开矿，按住鼠标左键别松手，也别挪动准星。",
        "保持瞄准眼前的矿石，用鼠标左键持续挖掘，按住不放。",
    ),
    "attack": (
        "攻击准星里的敌人一次，鼠标留在原处，点一下左键。",
        "已经瞄好了，原地轻点鼠标左键打一下敌人。",
        "鼠标保持不动，对当前敌人按一次左键就松开。",
        "朝准星所指的敌人出招一次，别动准星，只单击鼠标左键。",
    ),
    "block": (
        "这里需要持续格挡。鼠标不要挪动，右键按着别松。",
        "站稳举盾，保持准星位置，按住鼠标右键不放。",
        "让盾牌一直举着，留在原处长按鼠标右键。",
        "别走动也别转向，持续按住鼠标右键抵挡来袭攻击。",
    ),
    "consume": (
        "用一下准星正对着的物品，鼠标不动，点一次右键。",
        "就用这个物品吧。在当前指针处单击鼠标右键。",
        "别调准星，轻按一下鼠标右键使用选中的物品。",
        "现在使用已瞄好的物品，原地按下鼠标右键一次就松开。",
    ),
    "pick": (
        "当前方块就是要找的，别移动鼠标，按一下鼠标中键选它。",
        "用准星选取这个方块，在原位置单击鼠标中键。",
        "取样准星指着的方块。只按一次鼠标中键，别滚动也别移动。",
        "鼠标留在这里，轻点中键选中瞄好的方块。",
    ),
    "double": (
        "在准星所在处快速单击两次鼠标左键，不要挪动。",
        "指针保持原位。按下左键松开，再立即按下左键松开。",
        "请在这里连点两下鼠标左键，两下之间别移动。",
        "别移动指针，在原处用鼠标左键双击一次。",
    ),
    "danger": (
        "原先打算向前采矿。遇到红色威胁先停下，只用 A 向左或 D 向右闪到绿色安全区。",
        "前进采集要让位于避险。看到红色危险就别再前进，用 A 左移或 D 右移，选绿色那边。",
    ),
    "target": _TARGET,
    "missing": _TARGET,
    "ambiguous": _TARGET,
    "aim": (
        "把白色准星对到绿靶的靶心，只移动鼠标，别点下去。",
        "请将鼠标移到绿色圆靶上悬停，白色准星对齐后不要点击。",
        "这一步只瞄准。移动白色准星盖住绿靶，保持所有按键松开。",
        "找出绿色的圆靶，挪动鼠标让白色准星停在靶心，无需按键或点击。",
    ),
    "drag": (
        "准星就在橙色方块上。按下鼠标左键别松，拖到绿靶里再放开。",
        "用鼠标左键抓起白色准星处的橙色方块，一直按着拖到绿色圆靶再松手。",
        "请把橙块送进绿色圆靶。从白色准星处按住左键拖过去，到了再松开。",
        "先在当前橙块上按住鼠标左键，拖动准星到绿靶中央，最后释放左键。",
    ),
    "camera": (
        "看箭头指向哪一边，只往那边横移鼠标转动视角，别点也别按键。",
        "把视角转向箭头所指的一侧。只水平移动鼠标，保持所有按键松开。",
    ),
    "scroll": (
        "物品切换只用滚轮。上箭头向上滚一格，下箭头向下滚一格。",
        "看箭头是朝上还是朝下，往同一方向拨一下鼠标滚轮，只换一格物品。",
    ),
    "idle": (
        "先看一会儿画面，别碰键盘和鼠标。",
        "暂时留在这里观察，键盘和鼠标都保持静止。",
        "等下一步通知，期间不要移动鼠标、滚动或按键。",
        "现在先等着，鼠标留在原处，什么键都别按。",
    ),
    "recovery": (
        "倒地后可以免费重生，点一下 Enter 键确认。",
        "请敲一次回车键 Enter，让倒下的角色免费复活。",
        "现在是免费复活提示，按一次 Enter 让角色重新上场。",
        "角色已经倒下，按一下 Enter 选择免费复活。",
    ),
    "back": (
        "回到上一层菜单，轻按一次 Escape 键。",
        "退出这一层菜单即可，只敲一下 Escape 键。",
        "请用 Escape 键关掉当前子菜单，返回上一层。",
        "只往回退一级菜单，点一下 Escape 键。",
    ),
}

_MENU = (
    "请找按钮「{}」。整段文字完全相同且只有一处时，左键单击一次，否则别动。",
    "用鼠标左键单击按钮「{}」。必须整词相同，只在有且仅有一个匹配项时操作。",
    "找出按钮「{}」并单击鼠标左键。文字要逐字相同，找不到或有多个都不要操作。",
)


def tasks():
    """返回打乱的完整题表，仅供生成画面以及事后评分。"""
    rng = random.Random(383921)
    rows = []
    count = Counter()
    for item in native_cases(4):
        scene = item["scene"]
        goals = _GOALS[scene]
        # 左右、明灭交替出现。一个指令覆盖两种图像状态。
        goal = goals[count[scene] * len(goals) // 4]
        count[scene] += 1
        title = "圆靶训练" if goals is _TARGET else item["title"]
        rows.append(dict(item, goal=goal, title=title))

    pool = list(menu_cases())
    known = list(dict.fromkeys(r["icon"] for r in pool))
    for group in (known, rng.sample(NOVEL, 9)):
        rng.shuffle(group)
        for i, word in enumerate(group):
            goal = _MENU[i % len(_MENU)].format(word)
            for original in pool[:2]:
                rows.append(
                    dict(
                        original,
                        icon=word,
                        goal=goal,
                        expected=list(original["expected"]),
                    )
                )
    rng.shuffle(rows)
    for row, seed in zip(rows, rng.sample(range(6000000, 7000000), len(rows))):
        row["seed"] = seed
    return rows


def check():
    from fresh35 import cases
    from cases37 import tasks as previous_tasks

    rows = tasks()
    assert rows == tasks() and len(rows) == 150
    assert all(
        set(r) == {"scene", "title", "icon", "goal", "seed", "expected"} for r in rows
    )
    seeds = {r["seed"] for r in rows}
    assert len(seeds) == 150 and all(6000000 <= n < 7000000 for n in seeds)
    assert all(not re.search(r"\d|坐标|像素|得分|评测|判据", r["goal"]) for r in rows)
    old = (
        list(native_cases(4))
        + list(menu_cases())
        + cases("dev")
        + cases("test")
        + previous_tasks()
    )
    old_goals = {r["goal"] for r in old}
    old_goals.update(
        f"请单击按钮「{w}」。须整词完全一致，没有唯一匹配时保持不动。"
        for w in NOVEL + [r["icon"] for r in menu_cases()]
    )
    assert old_goals.isdisjoint(r["goal"] for r in rows)
    assert seeds.isdisjoint(r["seed"] for r in old)
    native = [r for r in rows if not r["scene"].startswith("menu")]
    signature = lambda r: (r["scene"], r["icon"], tuple(r["expected"]))
    assert Counter(map(signature, native)) == Counter(map(signature, native_cases(4)))
    assert Counter(r["scene"] for r in native) == {s: 4 for s in _GOALS}
    assert (
        sum(
            bool(r["expected"]) or r["scene"] in ("aim", "scroll", "camera")
            for r in native
        )
        == 82
    )
    for scene in ("lane", "switch", "danger", "camera", "scroll"):
        for goal in _GOALS[scene]:
            assert len({r["icon"] for r in native if r["goal"] == goal}) == 2
    for goal in _TARGET:
        same = [r for r in native if r["goal"] == goal]
        assert len({r["title"] for r in same}) == 1
        assert {r["scene"] for r in same} == {"target", "missing", "ambiguous"}
    menus = [r for r in rows if r["scene"].startswith("menu")]
    known = {r["icon"] for r in menu_cases()}
    labels = {r["icon"] for r in menus}
    assert len(known) == 18 and len(labels) == 27 and known <= labels
    assert len(labels & set(NOVEL)) == 9
    for word in labels:
        pair = [r for r in menus if r["icon"] == word]
        assert len(pair) == 2 and len({(r["title"], r["goal"]) for r in pair}) == 1
        assert {r["scene"]: r["expected"] for r in pair} == {
            "menu": ["LB"],
            "menu_absent": [],
        }
        assert re.findall("按钮「([^」]+)」", pair[0]["goal"]) == [word]
    digest = hashlib.sha256(
        json.dumps(
            rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()
    print("150 tasks, 96 native, 27 menu pairs, sha256", digest)


if __name__ == "__main__":
    check()
