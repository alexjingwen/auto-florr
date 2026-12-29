"""Lumine2 动作协议解析。返回本机服务的键名和整包鼠标总量，执行权限由各游戏单独校验。"""
import re
import string


_START = "<|action_start|>"
_SEP = "<|action_sep|>"
_END = "<|action_end|>"
_INTEGER = re.compile(r"[+-]?[0-9]+")

# 对应官方 client/lumine2_client/model/action_protocol.py 的 FORMAT_MAPPING。
# 使用固定的协议词表，工作进程和独立客户端均可在没有上游源码时解析。
_DIGITS = "Zero One Two Three Four Five Six Seven Eight Nine".split()
_NAMES = (
    [*string.ascii_uppercase, *_DIGITS, *(f"F{i}" for i in range(1, 13))]
    + "LB RB MB Caps Esc Escape Alt Ctrl Shift LALT LCTRL LSHIFT RAlt RCtrl RShift "
      "Space Tab Backspace Enter PrintScreen Insert Delete PageUp PageDown "
      "End Home Left Up Right Down ; = , - . / ` [ \\ ] '".split()
)
_KEYS = {name.casefold(): name for name in _NAMES}
_KEYS.update({str(i): name for i, name in enumerate(_DIGITS)})
_KEYS.update(lmb="LB", rmb="RB", mmb="MB", capslock="Caps",
             altright="RAlt", ctrlright="RCtrl", shiftright="RShift")


def parse_action(text):
    """兼容 mini_demo.parse_action，并接受官方规范名及其大小写变体。"""
    if not isinstance(text, str) or text.count(_START) != 1 or text.count(_END) != 1:
        raise ValueError("需要一个完整动作块")
    prefix, _, block = text.partition(_START)
    body, end, trailing = block.partition(_END)
    if not end or trailing.strip():
        raise ValueError("动作块末尾无效")
    header, *parts = body.split(_SEP)
    if not 1 <= len(parts) <= 6:
        raise ValueError("需要 1 到 6 个按键切片")
    fields = header.split()
    if len(fields) != 3 or not all(_INTEGER.fullmatch(v) for v in fields):
        raise ValueError("鼠标头需要三个整数")
    dx, dy, wheel = map(int, fields)
    if abs(dx) > 10000 or abs(dy) > 10000 or abs(wheel) > 120:
        raise ValueError("鼠标动作超出协议范围")

    slices = [[] for _ in range(6)]
    for i, part in enumerate(parts):
        for token in part.split():
            name = _KEYS.get(token.casefold()) if token.isascii() else None
            if name is None:
                raise ValueError(f"非法按键 {token!r}")
            slices[i].append(name)

    _, start, rest = prefix.partition("<|thought_start|>")
    thought, stop, _ = rest.partition("<|thought_end|>")
    return {"thought": thought if start and stop else "",
            "mouse": {"dx": dx, "dy": dy, "wheel": wheel}, "keys_33ms": slices}


def install(server):
    """使服务的历史帧校验、原生生成和动作记忆共用一个解析器。"""
    server.parse_action = parse_action
