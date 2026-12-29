"""只读 MC 回归语料。collect() 不连接游戏、不发输入、不导入模型。

同一世界的服务器死亡与角色重生是两个观察通道，不能相加当死亡次数。
pass/fail 仅针对 detail.check。移动与重生都不能证明已采集或找回物品。
原始日志会滚动，ID 用时间或样本键生成，不依赖滚动后的文件行号。
"""

import hashlib
import json
import math
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path.home() / ".dsh/team-game"
HEX = re.compile(r"[a-f0-9]{64}")
KEYS = frozenset(("w", "a", "s", "d", "Space", "Shift", "LB", "RB", "Control"))
HOSTILES = {
    "zombie",
    "skeleton",
    "witch",
    "creeper",
    "spider",
    "phantom",
    "pillager",
    "husk",
    "drowned",
    "zombie_villager",
}
ITEMS = {
    "dirt",
    "grass_block",
    "stick",
    "crafting_table",
    "rotten_flesh",
    "apple",
    "bread",
    "cobblestone",
    "stone",
    "wooden_sword",
    "wooden_pickaxe",
    "wooden_axe",
    "sand",
    "coal",
    "torch",
    "wheat_seeds",
    "chest",
    "bamboo",
    "sugar_cane",
}
ITEMS.update(
    f"{w}_{part}"
    for w in (
        "oak",
        "jungle",
        "birch",
        "spruce",
        "acacia",
        "dark_oak",
        "cherry",
        "mangrove",
    )
    for part in ("log", "wood", "planks", "slab", "sapling", "leaves")
)
REASONS = {
    "目标已变化": "target_changed",
    "target not in reach": "out_of_reach",
    "No path to the goal!": "unreachable",
    "block changed": "block_changed",
    "wood collected": "wood_collected",
    "crafted": "crafted",
    "Digging aborted": "dig_aborted",
}


def _rows(path, marker=None):
    if not path.is_file() or path.is_symlink():
        return
    with path.open("rb") as stream:
        for i, line in enumerate(stream, 1):
            if marker and marker not in line:
                continue
            try:
                row = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if isinstance(row, dict):
                yield i, row


def _sha(path):
    if not path.is_file() or path.is_symlink():
        return None
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _event(path, key, scenario, detail, outcome="observed", digest=None, frame=None):
    uid = hashlib.sha256(str(key).encode()).hexdigest()[:24]
    detail.setdefault("training_exposure", ["unknown"])
    r = {
        "domain": "minecraft",
        "scenario": scenario,
        "kind": "replay" if digest else "trace",
        "source": path.relative_to(ROOT.parent.parent).as_posix(),
        "id": "mc-" + uid,
        "outcome": outcome,
        "detail": detail,
    }
    if digest:
        detail["frame"] = frame.relative_to(path.parent).as_posix()
        r["digest"] = digest
    return r


def _keys(packet):
    return sorted(
        {key for part in (packet or {}).get("keys", []) for key in part if key in KEYS}
    )


def _number(value):
    return (
        round(value, 3)
        if type(value) in (float, int) and math.isfinite(value)
        else None
    )


def _items(raw):
    out = {}
    for item, n in raw.items() if isinstance(raw, dict) else (raw or []):
        if type(n) is int:
            name = item if item in ITEMS else "other"
            out[name] = out.get(name, 0) + n
    return out


def _turns():
    # The latest telemetry is a post-action observation. Only explicit deltas
    # refer to the same turn's pre-action inventory. Never chain across joins.
    for name in ("actor-turns.previous", "actor-turns.jsonl"):
        path = ROOT / "logs" / name
        for line, row in _rows(path):
            if row.get("game") != "minecraft" or not row.get("time"):
                continue
            for slot, receipt in (row.get("inputs") or {}).items():

                def get(field, row=row, slot=slot):
                    return (row.get(field) or {}).get(slot)

                role = get("roles") or {}
                result = get("results") or {}
                status = result.get("status")
                keys = _keys(get("packets"))
                hp = _number(get("health"))
                safety = get("safety") or {}
                foe = safety.get("enemy")
                d = {
                    "line": line,
                    "hp_after": hp,
                    "food_after": _number(get("food")),
                    "enemy_after": foe if foe in HOSTILES else "other" if foe else None,
                    "night_after": safety.get("night") is True,
                    "wet_after": safety.get("wet") is True,
                    "urgent": bool(role.get("urgent")),
                    "proposed_keys": keys,
                    "inputs": receipt if type(receipt) is int else None,
                }
                if get("inventory") is not None:
                    d["inventory_after"] = _items(get("inventory"))
                    d["inventory_after_empty"] = not get("inventory")
                if result.get("delta") is not None:
                    d["delta"] = _items(result["delta"])
                outcome = "observed"
                if status == "respawned":
                    # The logger resets start to end on life changes.
                    scenario = "respawn"
                    d["check"] = "positive_health_after_life_change"
                    if hp is not None:
                        outcome = "pass" if hp > 0 else "fail"
                elif isinstance(status, dict):
                    op, target = status.get("kind"), status.get("name")
                    scenario = (
                        op
                        if op in {"gather", "craft", "eat", "place", "equip", "secure"}
                        else "interaction"
                    )
                    d.update(
                        target=target if target in ITEMS else "other",
                        receipt_ok=status.get("ok")
                        if type(status.get("ok")) is bool
                        else None,
                        reason=REASONS.get(status.get("detail"), "other"),
                    )
                    delta = d.get("delta", {})
                    inventory = d.get("inventory_after", {})
                    expected = {target, "dirt"} if target == "grass_block" else {target}
                    gained = any(
                        0 < delta.get(item, 0) <= inventory.get(item, 0)
                        for item in expected
                        if item in ITEMS
                    )
                    if status.get("ok") is False:
                        d["check"] = "interaction_accepted"
                        outcome = "fail"
                    elif status.get("ok") is True:
                        if op == "gather" and gained:
                            d["check"] = "expected_drop_added"
                            outcome = "pass"
                        elif op == "craft" and gained:
                            d["check"] = "crafted_item_added"
                            outcome = "pass"
                        elif op == "eat" and delta.get(target, 0) < 0:
                            d["check"] = "food_item_consumed"
                            outcome = "pass"
                elif d["urgent"]:
                    scenario = "danger_response"
                elif d.get("delta"):
                    scenario = "inventory_change"
                elif role.get("task") == "wait":
                    scenario = "wait"
                elif set(keys) & {"LB", "RB"}:
                    scenario = "interaction_input"
                elif set(keys) & {"w", "a", "s", "d", "Space"}:
                    scenario = "movement_input"
                else:
                    scenario = "no_input" if receipt == 0 else "other_input"
                a, b = get("start"), get("end")
                if status != "respawned" and a and b:
                    d["horizontal_distance"] = round(
                        math.hypot(a["x"] - b["x"], a["z"] - b["z"]), 3
                    )
                yield _event(path, ("turn", row["time"], slot), scenario, d, outcome)

    path = ROOT / "logs/mc-reserves.jsonl"
    for line, row in _rows(path):
        if not re.fullmatch(r"AutoTeam_[A-F]", str(row.get("username"))):
            continue
        if not isinstance(row.get("stored"), dict) or not row.get("time"):
            continue
        yield _event(
            path,
            ("reserve", row["time"], row["username"]),
            "inventory_reserve",
            {"line": line, "stored_items": _items(row["stored"])},
        )


def _deaths():
    # Fixed local bot roster only. Do not retain player names, chat or raw lines.
    path = ROOT / "app/mc-server.log"
    if not path.is_file():
        return
    pat = re.compile(
        r"^\[\d\d:\d\d:\d\d\] \[Server thread/INFO\]: AutoTeam_[A-F] (.+)$"
    )
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line, s in enumerate(stream, 1):
            m = pat.match(s)
            if not m:
                continue
            msg = m.group(1)
            if msg.startswith("drowned"):
                scenario = "death_drowning"
            elif msg.startswith(("hit the ground too hard", "fell from")):
                scenario = "death_fall"
            elif msg.startswith(
                (
                    "was slain by ",
                    "was shot by ",
                    "was killed by ",
                    "was blown up by ",
                    "was burned to a crisp while fighting ",
                )
            ):
                scenario = "combat_death"
            else:
                continue
            foe = next(
                (
                    name
                    for name in sorted(HOSTILES, key=len, reverse=True)
                    if name.replace("_", " ") in msg.lower()
                ),
                None,
            )
            yield _event(
                path,
                ("server", line, s),
                scenario,
                {"line": line, "enemy": foe, "check": "survival_at_death_event"},
                "fail",
            )


def _wood():
    # Historical Mineflayer runs include native and assisted actions. Never
    # attribute all receipts to the model. Read only the woodResult schema.
    for session in sorted((ROOT / "app/runs").glob("local-minecraft-*")):
        if (
            not re.fullmatch(r"local-minecraft-(?:\d+-)+\d+", session.name)
            or session.is_symlink()
        ):
            continue
        path = session / "steps.jsonl"
        for line, r in _rows(path, b"woodResult"):
            if r.get("controller") != "mineflayer":
                continue
            for idx, c in enumerate(r.get("commands") or []):
                if not isinstance(c, dict) or c.get("type") != "woodResult":
                    continue
                phase = c.get("phase")
                if phase not in {
                    "dig",
                    "approach",
                    "pickup",
                    "failed",
                    "look",
                    "clear-leaves",
                    "refresh",
                    "evade",
                    "skip-stalled-drop",
                }:
                    continue
                src = c.get("source")
                d = {
                    "line": line,
                    "actor": src
                    if src
                    in {"lumine2", "safety-assist", "idle-assist", "pickup-assist"}
                    else "unknown",
                    "logs_before": _number(c.get("before")),
                    "logs_after": _number(c.get("logs")),
                }
                if c.get("block") in ITEMS:
                    d["block"] = c["block"]
                outcome = "observed"
                if phase == "failed":
                    d.update(
                        reason=REASONS.get(c.get("reason"), "other"),
                        check="wood_interaction",
                    )
                    outcome = "fail"
                elif phase == "dig" and None not in (d["logs_before"], d["logs_after"]):
                    d["check"] = "logs_increased_at_receipt"
                    outcome = "pass" if d["logs_after"] > d["logs_before"] else "fail"
                frame = Path(r.get("shot") or "").name
                digest = (
                    _sha(session / frame)
                    if re.fullmatch(r"frame-\d+\.png", frame)
                    else None
                )
                yield _event(
                    path,
                    ("wood", session.name, line, idx),
                    "wood_" + phase.replace("-", "_"),
                    d,
                    outcome,
                    digest,
                    session / frame,
                )


def _exposure():
    # These are manifest memberships, not proof of actual gradient updates.
    index = defaultdict(set)
    pool = ROOT / "training/autoresearch/ongoing/pool/records.jsonl"
    for _, r in _rows(pool):
        if r.get("game") == "mc" and r.get("split") in {"train", "validation"}:
            index[r.get("frame")].add(r["split"])
    for name in ("scale28", "real28", "mix28"):
        path = Path(__file__).resolve().parents[1] / name / "manifest.json"
        if path.is_file():
            for r in json.loads(path.read_text()):
                if r.get("game") != "mc" or r.get("split") not in {"train", "valid"}:
                    continue
                for k in (r.get("episode"), Path(r.get("frame", "")).stem):
                    if k and HEX.fullmatch(k):
                        index[k].add("train" if r["split"] == "train" else "validation")
    return index


def _replays():
    exposure = _exposure()
    for folder in ("actor-progress/minecraft", "actor-review"):
        for path in sorted((ROOT / "training" / folder).glob("*/sample.json")):
            key = path.parent.name
            if not HEX.fullmatch(key):
                continue
            try:
                r = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            if r.get("game") != "minecraft":
                continue
            first = _sha(path.with_name("actor.png"))
            last = _sha(path.with_name("after.png"))
            if (
                not first
                or not last
                or first != r.get("before")
                or last != r.get("after")
            ):
                continue
            proof = r.get("evidence") or {}
            d = {
                "keys": _keys(r.get("action")),
                "after_digest": last,
                "after_frame": "after.png",
                "training_exposure": sorted(
                    exposure.get(key, set()) | exposure.get(first, set())
                )
                or ["review_pool_unknown"],
            }
            outcome = "observed"
            scenario = "empty_action" if r.get("reason") == "empty" else "review"
            if proof.get("kind") == "travel":
                scenario = "movement"
                hp = proof.get("health") or []
                dist = _number(proof.get("displacement"))
                d.update(horizontal_distance=dist, health=[_number(h) for h in hp])
                if len(hp) == 2 and None not in d["health"] and dist is not None:
                    d["check"] = "move_0.25_to_4_without_hp_loss"
                    outcome = (
                        "pass"
                        if r.get("receipt") and 0.25 <= dist <= 4 and hp[1] >= hp[0] > 0
                        else "fail"
                    )
            yield _event(
                path,
                ("review", key),
                scenario,
                d,
                outcome,
                first,
                path.with_name("actor.png"),
            )
    for path in sorted((ROOT / "training").glob("mc-*/steps.jsonl")):
        if not re.fullmatch(r"mc-\d{8}-\d{6}", path.parent.name):
            continue
        for line, r in _rows(path):
            name = Path(r.get("frame") or "").stem
            if not HEX.fullmatch(name):
                continue
            frame = path.parent / "frames" / name[:2] / (name + ".png")
            if _sha(frame) != name:
                continue
            state = r.get("state") or {}
            ack = r.get("ack") or {}
            applied = ack.get("applied") or []
            d = {
                "line": line,
                "hp_before": _number(state.get("health")),
                "food_before": _number(state.get("food")),
                "applied_count": len(applied),
                "ui_open": bool((state.get("ui") or {}).get("open")),
                "training_exposure": sorted(exposure.get(name, set()))
                or ["training_archive_unknown"],
            }
            if any(a.get("primary") == "swing" for a in applied):
                scenario = "swing_input"
            elif any(a.get("move") for a in applied):
                scenario = "movement_input"
            elif any(a.get("look") for a in applied):
                scenario = "look_input"
            else:
                scenario = "idle_input"
            yield _event(
                path,
                ("archive", path.parent.name, line),
                scenario,
                d,
                digest=name,
                frame=frame,
            )


def collect():
    """Stream sanitized evidence. These records are historical, not a held-out test."""
    seen = set()
    for source in (_turns, _deaths, _wood, _replays):
        for row in source():
            if row["id"] not in seen:
                seen.add(row["id"])
                yield row
