"""独立的历史动作参考题。只核对动作相似性，不估算游戏胜率。

排除 reward34 全部训练/开发输入、scope33 冻结包及原始参考底图、
round35 已收集的试场图。记录来自旧局，不保证同一游戏素材或同一局
的其他时间点未曾出现。模型只应收到 frame、goal，其他字段用于审计。
"""

from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import zipfile

import cv2
import numpy as np

from paths34 import HERE, ROOT, SOURCE
from export_games import verified, encode
from probe_games import samples
from lumine_protocol import parse_action
from team_vision import packet
from florr_actor import draw_cursor

DEST = HERE / "cross35"
DATA = ROOT / "training"
GOALS = {
    "mine": "点击一个与已揭开空格相邻的安全格，避开地雷。",
    "target": "移动到圆形目标并单击一次。",
    "coord": "沿顺时针方向，单击当前指针所在圆点的下一颗青色圆点。",
    "dock": "从飞船中心按住左键拖向港口。",
    "lights": "关掉蓝框内的亮灯，只按一次键。",
    "florr": "找到断线提示中的「确定」按钮，移动并单击一次。",
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def rgb(im):
    return sha(cv2.cvtColor(im, cv2.COLOR_BGR2RGB).tobytes())


def records(path):
    if path.is_file():
        with path.open("rb") as stream:
            for line in stream:
                if line.strip():
                    yield json.loads(line)


def exclusions():
    snap = SOURCE / "scope33/snapshot"
    with zipfile.ZipFile(snap / "evaluation.zip") as archive:
        block = {Path(n).stem for n in archive.namelist() if n.endswith(".png")}
        original = {
            r["detail"]["original_rgb"]
            for r in map(json.loads, archive.open("evaluation.jsonl"))
            if r["domain"] == "reference"
        }
    if len(block) < 4641 or len(original) != 37:
        raise ValueError("Incomplete evaluation snapshot")
    manifest = json.loads((HERE / "manifest.json").read_bytes())
    for r in manifest:
        block.add(r["sha256"])
    for folder in (HERE / "round35", HERE / "test_inputs"):
        block.update(sha(f.read_bytes()) for f in folder.glob("*.png"))
    for log in [
        DATA / "batch01/predictions.jsonl",
        *(DATA / "bench01").glob("*.jsonl"),
    ]:
        for row in records(log):
            name = row.get("frame", "")
            if re.fullmatch(r"[a-z]+-[a-f0-9]+/\d+\.png", name):
                frame = DATA / "batch01" / name
                if frame.is_file():
                    block.add(sha(frame.read_bytes()))
    return block, original


def local(game):
    # The recorded mouse follows prior clicks. A drag starts after approaching the ship.
    roots = [DATA / "batch01"] if game == "coord" else [SOURCE / "scale28/episodes"]
    for root in roots:
        for path in sorted(root.glob(game + "-*/episode.json")):
            info = json.loads(path.read_bytes())
            if info["source"] != "ego-local-policy" or info["summary"]["game"] != game:
                continue
            for r, _, pointer in samples(path):
                if not verified(game, r):
                    continue
                i = r["step"]
                if game == "dock":
                    pointer = r["action"]["drag"][:2]
                if game == "coord":
                    dots = [x["point"] for x in r["before"]["targets"]]
                    if (
                        len(dots) != 3
                        or pointer not in dots
                        or dots[(dots.index(pointer) + 1) % 3] != r["action"]["click"]
                    ):
                        continue
                ref = packet(parse_action(encode(r["action"], pointer)))
                before = path.parent / f"{i}.png"
                yield (
                    before,
                    path.parent / f"{i}-after.png",
                    pointer,
                    GOALS[game],
                    ref,
                    "verified_game_score",
                )


def hide_coord_diagnostics(im):
    """Keep the original score and playfield. Remove DOTS and LAST numeric hints."""
    background = im[0, 0].copy()
    fg = np.any(im != background, axis=2)
    field = np.flatnonzero(fg.sum(axis=1) > im.shape[1] * 0.4)
    if len(field) != 360 or field[-1] - field[0] != 359:
        raise ValueError("Unexpected coordinate game layout")
    header = np.flatnonzero(fg[: field[0]].any(axis=0))
    gaps = np.diff(header)
    if gaps.max() < 12:
        raise ValueError("Cannot separate coordinate hints")
    im[: field[0], header[gaps.argmax()] + 1 :] = background
    im[field[-1] + 1 :] = background


def keyboard(game):
    # This separate archive has explicit lane and lit-cell receipts.
    for folder in ("longer", "focus8347", "guided271828", "guided8347"):
        root = ROOT / "flow14" / folder / game
        for r in records(root / "results.jsonl"):
            a, b, cmd = r["before"], r["after"], r["command"]
            if not (
                r["valid"] and cmd and b["sent"] and not b["done"] and not a["done"]
            ):
                continue
            if (
                cmd["dx"]
                or cmd["dy"]
                or any(cmd["keys"][1:])
                or len(cmd["keys"][0]) != 1
            ):
                continue
            key = cmd["keys"][0][0]
            if game == "runner":
                sign = {"ArrowUp": -1, "ArrowDown": 1}.get(key)
                if not sign or b.get("lane") != a.get("lane", -100) + sign:
                    continue
                goal = "向上换一条跑道。" if sign < 0 else "向下换一条跑道。"
                check = "lane_changed"
            else:
                if (
                    key != "Space"
                    or a["cell"] != b["cell"]
                    or b["score"] != a["score"] - 1
                    or set(a["lit"]) - set(b["lit"]) != {a["cell"]}
                ):
                    continue
                goal, check = GOALS[game], "lit_cell_off"
            i = r["i"]
            yield (
                root / f"{i}.png",
                root / f"{i + 1}.png",
                a["cursor"],
                goal,
                cmd,
                check,
            )


def minecraft():
    # The locked first-person view uses the viewport centre as the crosshair.
    directions = {
        "A": ("left", "向左侧移一步。"),
        "D": ("right", "向右侧移一步。"),
        "W": ("forward", "朝正前方走一步。"),
    }
    for path in sorted((ROOT / "app/runs").glob("local-minecraft-26-1-*/steps.jsonl")):
        rows = list(records(path))
        for r, following in zip(rows, rows[1:]):
            if r.get("executor") != "mlx:lumine2" or r.get("viewMode") != "offscreen":
                continue
            if not r["parseOk"] or any(r["mouse"].values()) or r.get("ignored"):
                continue
            keys = set(r["modelKeys"])
            if len(keys) != 1 or len(r["commands"]) != 1:
                continue
            key = next(iter(keys))
            proof = r["commands"][0]
            if (
                proof.get("type") != "inputResult"
                or proof["ignored"]
                or not proof["applied"]
            ):
                continue
            ref = packet({"mouse": r["mouse"], "keys_33ms": r["keys_33ms"]})
            if not ref or set(k for part in r["keys_33ms"] for k in part) != keys:
                continue
            if key in directions:
                motion, goal = directions[key]
                if not any(motion in s.get("held", ()) for s in proof["applied"]):
                    continue
                p, q = r["observation"]["pos"], following["observation"]["pos"]
                if sum((p[k] - q[k]) ** 2 for k in "xz") < 0.01:
                    continue
                check = "movement_receipt_and_displacement"
            elif key == "LB" and r["observation"]["cursor"] == "grass_block":
                if not any(
                    s.get("lb") == "press" and s.get("block") == "grass_block"
                    for s in proof["applied"]
                ):
                    continue
                if len(r["modelKeys"]) < 2:
                    continue
                goal, check = "准星保持不动，按住鼠标左键挖草方块。", "dig_press_only"
            else:
                continue
            f, g = (path.parent / Path(x["shot"]).name for x in (r, following))
            yield f, g, "centre", goal, ref, check


def reconnect():
    candidates = []
    for path in sorted((DATA / "actor-reconnect").glob("*/sample.json")):
        r = json.loads(path.read_bytes())
        e, sent = r["evidence"], r["receipt"]
        fb = e.get("feedback", {})
        if not (
            r["objective"]["task"] == "ack"
            and e["kind"] == "transition"
            and e["state"] in ("lobby", "playing")
            and fb.get("clicked")
            and fb.get("insideAfter")
            and any("LB" in x for x in sent["keys"])
        ):
            continue
        if not all(r["action"][key] == sent[key] for key in ("dx", "dy", "keys")):
            continue
        f, g = path.with_name("actor.png"), path.with_name("after.png")
        if sha(f.read_bytes()) != r["before"] or sha(g.read_bytes()) != r["after"]:
            continue
        start = (sent["cursor"][0] - sent["dx"], sent["cursor"][1] - sent["dy"])
        candidates.append((r["time"], f, g, start, r["action"]))
    for _, f, g, start, action in sorted(candidates):
        yield f, g, start, GOALS["florr"], action, "confirmed_click_and_transition"


def build():
    block, original = exclusions()
    DEST.mkdir(mode=0o700, exist_ok=True)
    rows = []
    for game in ("target", "dock", "mine", "coord", "lights", "runner", "mc", "florr"):
        stream = (
            minecraft()
            if game == "mc"
            else reconnect()
            if game == "florr"
            else keyboard(game)
            if game in ("lights", "runner")
            else local(game)
        )
        n = 0
        for f, g, pointer, goal, ref, check in stream:
            if not (f.is_file() and g.is_file() and ref and not re.search(r"\d", goal)):
                continue
            first, last = sha(f.read_bytes()), sha(g.read_bytes())
            if first == last or {first, last} & block:
                continue
            im, after = cv2.imread(str(f)), cv2.imread(str(g))
            if im is None or after is None:
                continue
            raw, end = rgb(im), rgb(after)
            if raw == end or {raw, end} & original:
                continue
            h, w = im.shape[:2]
            if pointer == "centre":
                pointer = (w // 2, h // 2)
            if not (0 <= pointer[0] < w and 0 <= pointer[1] < h):
                continue
            if game == "coord":
                hide_coord_diagnostics(im)
            draw_cursor(im, pointer)
            marked = rgb(im)
            if game == "florr" and marked != raw:
                continue  # the verified actor image already contains that exact cursor
            ok, buf = cv2.imencode(".png", im, [cv2.IMWRITE_PNG_COMPRESSION, 1])
            digest = sha(buf.tobytes())
            if not ok or digest in block or marked in original:
                continue
            uid = f"cross-{game}-{first[:12]}"
            out = DEST / (uid + ".png")
            out.write_bytes(buf.tobytes())
            source = (
                f.relative_to(ROOT.parent.parent).as_posix()
                if f.is_relative_to(ROOT)
                else "live/" + f.relative_to(SOURCE).as_posix()
            )
            rows.append(
                dict(
                    id=uid,
                    frame=str(out.resolve()),
                    game=game,
                    goal=goal,
                    reference=ref,
                    source=source,
                    check=check,
                    digest=digest,
                    original_sha256=first,
                    original_rgb=raw,
                    after_sha256=last,
                )
            )
            original.update((raw, marked))
            block.update((first, digest))
            n += 1
            if n == 4:
                break
    return rows


if __name__ == "__main__":
    cases = build()
    (DEST / "manifest.json").write_text(json.dumps(cases, ensure_ascii=False))
    print(Counter(r["game"] for r in cases))
