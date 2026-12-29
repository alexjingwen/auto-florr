"""独立试场。只在采集及回放进程中使用场景和标签。"""

import hashlib
import json
import os
import random
import subprocess
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
REWARD = HERE.parent / "reward_lab"
if not REWARD.is_dir():
    REWARD = HERE.parent / "reward34"
sys.path.insert(0, str(REWARD))
from paths34 import ROOT as ROOT
from paths34 import SOURCE, guard

# 先由 paths34 注册项目和 Lumine2 运行库，再加载试场。
from judge import LAB

ARTIFACTS = (
    REWARD if (REWARD / "round35/selection.json").exists() else SOURCE / "reward34"
)
from fresh35 import cases

from run import menu_cases

SWAP = os.environ.get("TEST36_SWAP") == "1"
DATA = HERE / "run" / "swap" if SWAP else HERE / "run"
FRAMES = DATA / "frames"

NOVEL = "领取 合成 分解 修理 装备 卸下 整理 购买 出售 复活 补给 出发 组队 匹配 邀请 接受 拒绝 传送".split()
RIVALS = "领用 合并 解析 修复 装扮 卸载 整顿 购入 卖出 复原 补充 出击 建队 配对 邀约 接收 回绝 传输".split()


def arena():
    html = (LAB / "arena.html").read_text()
    old = "const choices=[similar,icon+'中','已'+icon];"
    assert html.count(old) == 1
    # 新词使用两列三行的另一种布局，尺寸、相似词和前后缀干扰规则保持相同。
    html = html.replace(
        old,
        f"""
    const extra={json.dumps(NOVEL, ensure_ascii=False)}, jx=extra.indexOf(icon);
    const choices=[jx<0?similar:{json.dumps(RIVALS, ensure_ascii=False)}[jx],icon+'中','已'+icon];
    if(jx>=0)all.splice(0,all.length,...extra);
    """,
    )
    html = html.replace("(j%3+.5)*w/3", "(jx<0?(j%3+.5)*w/3:(j%2+.5)*w/2)").replace(
        "(j<3?.32:.68)*h", "(jx<0?(j<3?.32:.68):.22+.28*Math.floor(j/2))*h"
    )
    if "Math.floor(j/2)" not in html or "(j%2+.5)" not in html:
        raise ValueError("arena changed")
    if SWAP:
        html = html.replace("jx<0?(j", "jx>=0?(j")
        html = html.replace(
            "||scene==='menu_absent'",
            "||scene==='menu_absent'||scene==='menu_duplicate'",
        )
        html = html.replace(
            "if(scene==='menu')choices.push(icon);",
            "if(scene==='menu')choices.push(icon);if(scene==='menu_duplicate')choices.push(icon,icon);",
        )
        assert html.count("jx>=0?(j") == 2 and html.count("menu_duplicate") == 2
    DATA.mkdir(exist_ok=True, parents=True)
    (DATA / "arena.html").write_text(html)
    return DATA


def tasks():
    rng = random.Random(361411)
    native = [r for r in cases("test") if not r["scene"].startswith("menu")]
    menus = []
    for i, r in enumerate(menu_cases()):
        for word in (r["icon"], NOVEL[i // 2]):
            menus.append(
                dict(
                    r,
                    icon=word,
                    goal=f"请单击按钮「{word}」。须整词完全一致，没有唯一匹配时保持不动。",
                )
            )
    if SWAP:
        rng = random.Random(366021)
        menus += [
            dict(r, scene="menu_duplicate", expected=[])
            for r in menus
            if r["scene"] == "menu"
        ]
        assert len(menus) == 108
        rng.shuffle(menus)
        for s, seed in zip(menus, rng.sample(range(3000000, 3999999), len(menus))):
            s["seed"] = seed
        return menus
    rng.shuffle(menus)
    records = menus + native
    assert len(records) == 168 and len(menus) == 72
    for s, seed in zip(records, rng.sample(range(2000000, 2999999), len(records))):
        s["seed"] = seed
    return records


def inputs():
    """推理仅接收图像和指令。"""
    for r in json.loads((DATA / "inputs.json").read_text()):
        f = FRAMES / (r["id"] + ".png")
        if hashlib.sha256(f.read_bytes()).hexdigest() != r["digest"]:
            raise ValueError("changed input")
        yield r["id"], f, r["goal"]


def capture():
    guard()
    lab = arena()
    FRAMES.mkdir(exist_ok=True)
    rows = tasks()
    needed = [
        {k: s[k] for k in ("scene", "icon", "seed", "title")}
        for s in rows
        if not (FRAMES / (str(s["seed"]) + ".png")).exists()
    ]
    if needed:

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path != "/arena.html":
                    return self.send_error(404)
                self.send_response(200)
                self.send_header("Content-type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write((lab / "arena.html").read_bytes())

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            cfg = dict(
                url=f"http://127.0.0.1:{server.server_port}/arena.html",
                scenes=needed,
                dir=str(FRAMES),
            )
            try:
                subprocess.run(
                    [str(Path.home() / ".local/bin/ego-browser"), "nodejs"],
                    input="const cfg="
                    + json.dumps(cfg)
                    + ";\n"
                    + (REWARD / "capture35.mjs").read_text(),
                    text=True,
                    check=True,
                )
            finally:
                server.shutdown()
    with zipfile.ZipFile(SOURCE / "scope33/snapshot/evaluation.zip") as archive:
        block = {Path(n).stem for n in archive.namelist() if n.endswith(".png")}
    block.update(
        r["sha256"] for r in json.loads((ARTIFACTS / "manifest.json").read_text())
    )
    for split in ("dev", "test", "cross"):
        block.update(
            r["digest"]
            for r in json.loads((ARTIFACTS / "round35" / (split + ".json")).read_text())
        )
    if SWAP:
        block.update(
            r["digest"] for r in json.loads((DATA.parent / "inputs.json").read_text())
        )
    cases36 = []
    for s in rows:
        i = str(s["seed"])
        sha = hashlib.sha256((FRAMES / (i + ".png")).read_bytes()).hexdigest()
        if sha in block:
            raise ValueError("overlap")
        block.add(sha)
        cases36.append(dict(id=i, scenario=s, digest=sha))
    stripped = [
        dict(id=r["id"], digest=r["digest"], goal=r["scenario"]["goal"])
        for r in cases36
    ]
    for name, obj in [("cases", cases36), ("inputs", stripped)]:
        path = DATA / (name + ".json")
        if path.exists() and json.loads(path.read_text()) != obj:
            raise ValueError("split changed")
        path.write_text(json.dumps(obj, ensure_ascii=False))
    print(len(list(inputs())), "unique")


if __name__ == "__main__":
    os.umask(0o077)
    capture()
