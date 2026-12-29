"""独立的全场景评测归档。每种证据使用各自的判据，禁止导出为训练样本。"""

import argparse, csv, hashlib, io, json, os, re, shutil, zipfile
from collections import Counter, defaultdict
from pathlib import Path
import actions, arcade, board, florr, minecraft, panels, real, priority
from run import HERE, team_vision

GAMES = {"lights", "runner", "mine", "coord", "target", "dock"}
# 固定场景基线，不能从本轮采到的记录反推应测范围。
FROZEN_KEYS = frozenset(
    [
        "'",
        ",",
        "-",
        ".",
        "/",
        "0",
        "1",
        "2",
        "3",
        "4",
        "5",
        "6",
        "7",
        "8",
        "9",
        ";",
        "=",
        "ArrowDown",
        "ArrowLeft",
        "ArrowRight",
        "ArrowUp",
        "Backspace",
        "End",
        "Enter",
        "Escape",
        "Home",
        "LB",
        "MB",
        "PageDown",
        "PageUp",
        "RB",
        "Shift",
        "Space",
        "Tab",
        "[",
        "\\",
        "]",
        "`",
        "a",
        "b",
        "c",
        "d",
        "e",
        "f",
        "g",
        "h",
        "i",
        "j",
        "k",
        "l",
        "m",
        "n",
        "o",
        "p",
        "q",
        "r",
        "s",
        "t",
        "u",
        "v",
        "w",
        "x",
        "y",
        "z",
    ]
)
REQUIRED = {
    "native": set(
        "lane switch sprint jump move inventory slot mine attack block consume pick double danger target aim drag camera scroll idle missing ambiguous recovery back".split()
    ),
    "menus": {"menu", "menu_absent"},
    "glyph": {"menu", "menu_absent"},
    "transport": set(
        "chord click_LB click_MB click_RB continuous drag_LB drag_MB drag_RB hold_LB hold_MB hold_RB idle jump look mixed mouse_combo release scroll_down scroll_up single tap_gap wheel_key".split()
    ),
    "validation": set(
        "bad_chord bad_key bad_type bad_wheel ctrl_chord non_ascii overflow tab_follow tab_wheel too_long".split()
    ),
    "priority": set(
        ("minecraft_" + key)
        for key in (
            "healthy",
            "enemy",
            "wet",
            "wet_healthy",
            "critical",
            "damage",
            "healed",
            "dead",
            "unknown_hp",
            "creative",
        )
    )
    | {
        "florr_" + key
        for key in (
            "healthy",
            "low",
            "damage",
            "near",
            "far",
            "surrounded",
            "unknown_hp",
            "dead",
        )
    },
    "reference": GAMES | {"mc", "florr"},
    "arcade": GAMES,
    "board": {
        f"{layout}_{act}"
        for layout in ("canvas", "ground", "line")
        for act in ("drag", "two_clicks")
    },
    "targets": set(
        "dock_drag harbor_drag mine_click orchard_click star_abstain star_click switch_abstain switch_click target_click".split()
    ),
    "panels": {"click", "drag", "missing_click", "missing_drag"},
    "florr": set(
        "avoidance combat navigation pickup_search menu_enter disconnect_ack disconnect_dialog reconnect_to_play death_recovery inventory equipment craft tutorial wait".split()
    ),
    "minecraft": set(
        "combat_death death_fall death_drowning respawn movement danger_response wood_approach wood_dig wood_pickup inventory_reserve gather craft empty_action wait".split()
    ),
}
# 现场记录不均衡，出现一次只代表存在样本，不等于能力通过。
UNCONFIRMED = [
    "Florr 击杀归因",
    "Florr 掉落实际入包",
    "MC 复活后找回原掉落物",
    "MC 击杀归因",
    "自主棋局胜率",
    "长程多人协同胜率",
]


def collect():
    for source in (actions, real, panels, board, arcade, minecraft, florr, priority):
        yield from source.collect()


def validate(rows):
    ids = set()
    counters = defaultdict(Counter)
    words = defaultdict(set)
    single = set()
    images = set()
    for r in rows:
        key = r["id"]
        domain = r["domain"]
        scenario = r["scenario"]
        detail = r["detail"]
        if (
            domain not in REQUIRED
            or not scenario
            or key in ids
            or not key
            or r["outcome"] not in ("pass", "fail", "observed")
        ):
            raise ValueError(f"bad row or duplicate {key}")
        ids.add(key)
        counters[domain][scenario] += 1
        if domain in ("native", "menus", "panels", "reference"):
            if not r.get("digest") or r["digest"] in images:
                raise ValueError("reused input " + key)
            images.add(r["digest"])
            if r["outcome"] == "observed":
                raise ValueError("unscored " + key)
        if domain == "panels":
            words[bool(detail["target_present"])].add(detail["goal"])
        if domain == "transport" and scenario == "single":
            single.add(detail["case"]["cmd"]["keys"][0][0])
        if domain in ("native", "menus", "reference"):
            goal = detail["case"]["goal"] if domain != "reference" else detail["goal"]
            if re.search("[0-9]", goal):
                raise ValueError("coordinate prompt " + key)
    for scenario in REQUIRED["menus"]:
        covered = {
            r["detail"]["case"]["icon"]
            for r in rows
            if r["domain"] == "menus" and r["scenario"] == scenario
        }
        if covered != set(panels.WORDS):
            raise ValueError("incomplete native menu prompts")
    paired = {
        d: {r["detail"]["case"]["seed"]: r["digest"] for r in rows if r["domain"] == d}
        for d in ("menus", "glyph")
    }
    if paired["menus"] != paired["glyph"]:
        raise ValueError("menu frames not paired")
    missing = {
        d: sorted(s - set(counters[d]))
        for d, s in REQUIRED.items()
        if not s.issubset(counters[d])
    }
    if missing:
        raise ValueError(f"missing scenarios: {missing}")
    if min(counters["native"].values()) < 4:
        raise ValueError("each model probe needs four independent frames")
    if single != FROZEN_KEYS | set(team_vision._GAME_KEYS.values()):
        raise ValueError("input vocabulary incomplete")
    if any(words[flag] != set(panels.WORDS) for flag in (True, False)):
        raise ValueError("positive or absent words missing")


def summarize(rows):
    tables = defaultdict(Counter)
    details = defaultdict(Counter)
    for r in rows:
        tables[r["domain"]][r["outcome"]] += 1
        details[r["domain"], r["scenario"]][r["outcome"]] += 1
    by_task = defaultdict(Counter)
    for r in rows:
        if r["domain"] in ("native", "menus", "glyph", "reference"):
            action = r["detail"].get("requires_action", True)
            by_task[r["domain"] + ("_act" if action else "_wait")][
                r["detail"]["reason"]
            ] += 1
    summary = {
        name: dict(
            total=sum(v.values()),
            scenarios=sum(d == name for d, _ in details),
            cases={k: dict(c) for (d, k), c in sorted(details.items()) if d == name},
            **v,
        )
        for name, v in sorted(tables.items())
    }
    return dict(
        purpose="evaluation_only",
        records=len(rows),
        scenarios=len(details),
        domains=summary,
        insufficient=UNCONFIRMED,
        decisions={k: dict(v) for k, v in sorted(by_task.items())},
    )


def checked_path(text):
    p = Path(text)
    if p.is_absolute() or ".." in p.parts or not p.parts:
        raise ValueError(text)
    base = {
        ".dsh": Path.home(),
        "live": HERE.parents[1],
        "records": HERE,
        "team-game-lab": HERE.parents[1],
    }[p.parts[0]]
    if p.parts[0] == "live" and HERE.parent.name != "live":
        base = HERE.parent
    path = base / p
    if not path.resolve().is_relative_to(base.resolve()) or path.is_symlink():
        raise ValueError(text)
    return path


def sources(row):
    if not row.get("digest"):
        return
    f = checked_path(row["source"])
    detail = row["detail"]

    def sibling(name):
        p = Path(name)
        if p.is_absolute() or ".." in p.parts:
            raise ValueError(name)
        return f.parent / p

    yield "frame", sibling(detail["frame"]) if "frame" in detail else f, row["digest"]
    if detail.get("after_digest"):
        yield (
            "after",
            sibling(detail.get("after_frame", "after.png")),
            detail["after_digest"],
        )
    elif detail.get("next_frame"):
        yield "after", checked_path(detail["next_frame"]), None


def lines(records):
    return "".join(
        json.dumps(r, ensure_ascii=False, allow_nan=False, sort_keys=True) + "\n"
        for r in records
    )


def prompt(row):
    # 仅导出原生模型输入。答案、场景类别、参考动作、得分均留在独立文件。
    if row["domain"] not in ("reference", "native", "menus"):
        return None
    d = row["detail"]
    return dict(
        id=row["id"],
        image=row["frame"],
        goal=d["case"]["goal"] if "case" in d else d["goal"],
    )


def freeze(out):
    rows = list(collect())
    validate(rows)
    out.mkdir(mode=0o700, parents=True)
    stats = summarize(rows)
    seen = set()
    with zipfile.ZipFile(out / "evaluation.zip", "x", allowZip64=True) as z:
        for i, row in enumerate(rows):
            row["purpose"] = "evaluation_only"
            if i % 200 == 0 and shutil.disk_usage(out).free < 95 * 2**30:
                raise RuntimeError("disk budget")
            for role, path, expected in sources(row):
                if path.suffix != ".png" or path.is_symlink():
                    raise ValueError("unexpected image")
                data = path.read_bytes()
                if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                    raise ValueError(path.name)
                digest = hashlib.sha256(data).hexdigest()
                if expected and expected != digest:
                    raise ValueError("changed frame " + row["id"])
                row[role] = f"images/{digest}.png"
                if digest not in seen:
                    z.writestr(row[role], data)
                    seen.add(digest)
        stats.update(unique_images=len(seen))
        prompts = [p for row in rows if (p := prompt(row))]
        table = io.StringIO()
        writer = csv.writer(table)
        writer.writerow(["组别", "场景", "条数", "通过", "未通过", "仅观察"])
        for domain, s in stats["domains"].items():
            for case, counts in s["cases"].items():
                writer.writerow(
                    [
                        domain,
                        case,
                        sum(counts.values()),
                        *[counts.get(k, 0) for k in ("pass", "fail", "observed")],
                    ]
                )
        outputs = {
            "evaluation.jsonl": lines(rows),
            "model_inputs.jsonl": lines(prompts),
            "summary.json": json.dumps(stats, ensure_ascii=False, indent=2),
            "coverage.csv": "\ufeff" + table.getvalue(),
        }
        for name, value in outputs.items():
            (out / name).write_text(value, encoding="utf-8")
            z.writestr(name, value.encode(), compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("README.md", (HERE / "README.md").read_bytes())
    verify(out / "evaluation.zip")
    export_inputs(out / "evaluation.zip")
    with (out / "evaluation.zip").open("rb") as f:
        sha = hashlib.file_digest(f, "sha256").hexdigest()
    (out / "SHA256SUMS").write_text(sha + "  evaluation.zip\n")
    print(stats["records"], stats["scenarios"], stats["unique_images"], sha)


def export_inputs(path):
    """可直接传给评测端的小包不含答案、原始日志或历史回执。"""
    target = path.with_name("inputs.zip")
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(target, "x") as out:
        rows = [json.loads(line) for line in src.open("model_inputs.jsonl")]
        out.writestr("model_inputs.jsonl", lines(rows).encode("utf-8"))
        for r in rows:
            if set(r) != {"id", "goal", "image"} or not re.fullmatch(
                "images/[0-9a-f]{64}[.]png", r["image"]
            ):
                raise ValueError("unexpected stimulus fields")
            out.writestr(r["image"], src.read(r["image"]))
    with zipfile.ZipFile(target) as z:
        if z.testzip() or len(z.namelist()) != len(rows) + 1:
            raise ValueError("bad inputs archive")
        for r in rows:
            if hashlib.sha256(z.read(r["image"])).hexdigest() != Path(r["image"]).stem:
                raise ValueError(r["id"])


def verify(path):
    with zipfile.ZipFile(path) as z:
        rows = [json.loads(line) for line in z.open("evaluation.jsonl")]
        validate(rows)
        if [json.loads(line) for line in z.open("model_inputs.jsonl")] != [
            p for r in rows if (p := prompt(r))
        ]:
            raise ValueError("model input mismatch")
        files = {r[k] for r in rows for k in ("frame", "after") if k in r}
        if files != {f for f in z.namelist() if f.startswith("images/")}:
            raise ValueError("image set mismatch")
        for f in files:
            if hashlib.sha256(z.read(f)).hexdigest() != Path(f).stem:
                raise ValueError(f)
        if any(
            r["purpose"] != "evaluation_only"
            or ("digest" in r and r["frame"] != f"images/{r['digest']}.png")
            or (
                "after_digest" in r["detail"]
                and r.get("after") != f"images/{r['detail']['after_digest']}.png"
            )
            for r in rows
        ):
            raise ValueError("invalid evaluation manifest")
        if json.loads(z.read("summary.json")) != dict(
            summarize(rows), unique_images=len(files)
        ):
            raise ValueError("incorrect summary")


if __name__ == "__main__":
    os.umask(0o077)
    cli = argparse.ArgumentParser()
    cli.add_argument("output", type=Path)
    cli.add_argument("--verify", action="store_true")
    a = cli.parse_args()
    if a.verify:
        verify(a.output)
    else:
        freeze(a.output)
