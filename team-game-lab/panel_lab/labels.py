BUTTONS = (
    "确定",
    "确认",
    "取消",
    "继续",
    "开始",
    "返回",
    "重试",
    "重连",
    "连接",
    "关闭",
    "退出",
    "暂停",
    "恢复",
    "进入",
    "加入",
    "准备",
    "保存",
    "设置",
)
NEW_GAMES = {"forge", "fleet", "raid", "cabinet", "harbor", "studio", "orbit", "post"}


def absent(game, i):
    return i % 22 >= 18 if game in NEW_GAMES else i % 6 == 5
