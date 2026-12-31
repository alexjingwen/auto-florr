"""Create an isolated prompt variant. Change observations only. Never change legal actions."""

from pathlib import Path

src = Path("src/policy56.py")
if not src.exists():
    src = Path("policy56.py")
s = src.read_text()
a = r"""        s = re.sub(r"（背包已有\d+）.*$", "", label)"""
assert s.count(a) == 1
b = r"""        s = re.sub(r"（背包已有\d+）", "", label)
        s = s.replace("（放置后余0，可空一格）", " 空格+1")
        s = re.sub(r"（本次后余\d+不腾空格，累计成功放置(\d+)次可空一格）", r" 空格不变，第\1次+1", s)
        s = s.replace("（不腾空格）", " 空格不变")"""
s = s.replace(a, b)
s = s.replace(
    "核对同名续堆余量。",
    "先判断当前目标能否入包。空格为零且无同名续堆余量时，新物品不能进背包。比较所有方案的空格净变化、实际收益与成本。",
)
dest = Path("inventory")
dest.mkdir(exist_ok=True)
(dest / "policy_variant.py").write_text(s)
