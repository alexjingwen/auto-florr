import os, json, zipfile, random, re, hashlib
from collections import Counter
from pathlib import Path
from paths34 import HERE, SOURCE, guard, feature
from lumine_protocol import parse_action
from florr_actor import draw_cursor
import cv2


def packet(key="", dx=0, dy=0, n=1, wheel=0):
    keys = [" " + key if key and j < n else "" for j in range(6)]
    return (
        "<|action_start|>"
        + "<|action_sep|>".join([f"{dx} {dy} {wheel}", *keys])
        + "<|action_end|>"
    )


def digest(f):
    return hashlib.sha256(Path(f).read_bytes()).hexdigest()


def prepare():
    guard(True)
    (HERE / "frames").mkdir(exist_ok=True)
    (HERE / "features").mkdir(exist_ok=True)
    with zipfile.ZipFile(SOURCE / "scope33/snapshot/evaluation.zip") as archive:
        block = {Path(x).stem for x in archive.namelist() if x.endswith(".png")}
        reserved_rgb = {
            r["detail"]["original_rgb"]
            for r in map(json.loads, archive.open("evaluation.jsonl"))
            if r["domain"] == "reference"
        }
        if len(block) < 4641 or len(reserved_rgb) != 37:
            raise ValueError("incomplete exclusion list")
    rows = []
    seen = {}
    rng = random.Random(3409)

    def add(f, goal, action, group, game, split, source):
        a = parse_action(action)
        assert not re.search(r"\[\s*\d|\d+\s*[,，]\s*\d+", goal)
        h = digest(f)
        if h in block:
            return
        if seen.setdefault(h, split) != split:
            raise ValueError("overlap")
        active = any(a["keys_33ms"]) or any(a["mouse"].values())
        rows.append(
            dict(
                frame=str(f),
                goal=goal,
                action=action,
                group=group,
                game=game,
                split=split,
                source=source,
                active=active,
                sha256=h,
            )
        )

    for r in json.loads((SOURCE / "native28/full.json").read_text()):
        add(
            r["frame"],
            r["goal"],
            r["action"],
            "menu",
            r["kind"],
            r["split"],
            "synthetic",
        )
    arcade = json.loads((SOURCE / "scale28/full.json").read_text())
    for r in arcade:
        if (
            r["split"] == "train"
            and r["digest"] not in reserved_rgb
            and r["game"] in ("lights", "runner")
            and "光标" not in r["goal"]
            and "指针" not in r["goal"]
        ):
            hold = r["episode"] in {
                "runner-97543bb6659c",
                "runner-bac46a010ba9",
                "lights-970706c5110c",
            }
            add(
                r["frame"],
                r["goal"],
                r["action"],
                "arcade",
                r["game"],
                "valid" if hold else "train",
                r["episode"],
            )
    # 只有浏览器真实得分或经版面核对、未发输入的缺失题可用。画出原始指针，不画答案。
    for batch in range(1, 5):
        d = SOURCE / "link32" / f"batch{batch}"
        episodes = list(map(json.loads, (d / "scores.jsonl").read_text().splitlines()))
        rng.shuffle(episodes)
        for game in ("forge", "fleet", "raid"):
            for absent, count in [(True, 5), (False, 11)]:
                subset = [
                    r
                    for r in episodes
                    if r["game"] == game
                    and r["negative"] == absent
                    and (
                        (absent and not r["sent"])
                        or (
                            not absent
                            and r["sent"]
                            and r["hit"]
                            and r["after"]["status"] == "success"
                        )
                    )
                ]
                assert len(subset) >= count
                for r in subset[:count]:
                    fn = d / (r["key"] + ".png")
                    if digest(fn) in block:
                        continue
                    im = cv2.imread(str(fn))
                    draw_cursor(im, (r["x"], r["y"]))
                    f = HERE / "frames" / (r["key"] + ".png")
                    assert cv2.imwrite(str(f), im, [cv2.IMWRITE_PNG_COMPRESSION, 1])
                    label = (
                        packet()
                        if absent
                        else packet("LB", r["cmd"]["dx"], r["cmd"]["dy"])
                    )
                    add(
                        f,
                        "找到「" + r["goal"] + "」并单击，找不到就保持静止。",
                        label,
                        "panel",
                        game,
                        "valid" if batch == 4 else "train",
                        r["key"],
                    )
    # 这些是动作指令配对练习，严格区别于有游戏得分的示范。
    commands = [
        ("轻按一下空格键。", "Space", 1),
        ("按 W 朝前走。", "W", 6),
        ("点击鼠标左键一次。", "LB", 1),
        ("按住左键持续攻击。", "LB", 6),
        ("用右键使用物品。", "RB", 1),
        ("点一下鼠标中键。", "MB", 1),
        ("按住 Shift 和 W 奔跑。", "Shift W", 6),
        ("按 E 打开物品栏。", "E", 1),
        ("按 Esc 关闭菜单。", "Esc", 1),
        ("确认当前选项，按下回车。", "Enter", 1),
        ("按向上方向键。", "Up", 1),
        ("按向下方向键。", "Down", 1),
        ("按 A 向左躲开。", "A", 1),
        ("按 D 向右闪避。", "D", 1),
        ("按一次左方向键。", "Left", 1),
        ("按一次右方向键。", "Right", 1),
    ]
    waits = [
        "现在只观察，不要输入。",
        "保持静止，等下一帧再动。",
        "暂停操作，松开全部按键。",
        "回合结束，等待。",
    ]
    frames = [
        r
        for r in arcade
        if r["game"] in ("mine", "dock", "target")
        and r["split"] == "train"
        and r["digest"] not in reserved_rgb
        and digest(r["frame"]) not in block
    ]
    rng.shuffle(frames)
    for i, r in enumerate(frames[:192]):
        goal, key, n = commands[i % len(commands)]
        split = "valid" if i >= 160 else "train"
        add(
            r["frame"],
            goal,
            packet(key, n=n),
            "instruction",
            r["game"],
            split,
            "command",
        )
        if i % 3 == 0:
            add(
                r["frame"],
                rng.choice(waits),
                packet(),
                "instruction",
                r["game"],
                split,
                "wait",
            )
    for i, r in enumerate(rows):
        r["id"] = i
    print(
        Counter((r["split"], r["group"], r["active"]) for r in rows),
        len(rows),
        "cached",
        sum(feature(r).exists() for r in rows),
    )
    (HERE / "manifest.json").write_text(json.dumps(rows, ensure_ascii=False))


if __name__ == "__main__":
    os.umask(0o077)
    prepare()
