"""Combine current risk, mission and translated inventory queries without prescribing actions."""

from pathlib import Path
from functools import lru_cache
import json, re
import game_knowledge, strategy53


@lru_cache(maxsize=1)
def locale():
    root = Path.home() / ".minecraft/assets"
    for idx in sorted(
        (root / "indexes").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True
    ):
        try:
            digest = json.loads(idx.read_bytes())["objects"][
                "minecraft/lang/zh_cn.json"
            ]["hash"]
            if not re.fullmatch("[a-f0-9]{40}", digest):
                continue
            path = root / "objects" / digest[:2] / digest
            if path.stat().st_size > 8000000:
                continue
            return json.loads(path.read_bytes())
        except (OSError, ValueError, TypeError, KeyError):
            continue
    return {}


def names(state):
    items = list(
        dict.fromkeys(
            [state.get("selected")] + [k for k, n in state.get("inventory", []) if n]
        )
    )
    terms = locale()
    text = []
    for name in items:
        if not name:
            continue
        label = next(
            (
                terms.get(f"{cat}.minecraft.{name}")
                for cat in ("item", "block")
                if terms.get(f"{cat}.minecraft.{name}")
            ),
            name,
        )
        text.append(label)
    return " ".join(text)


def library(states, previous, mission):
    current = "\n".join(strategy53.describe(s, previous, k) for k, s in states.items())
    main = game_knowledge.context("minecraft", query=current)
    if not mission or not main.get("nodes"):
        return main
    items = " ".join(names(s) for s in states.values())
    # A crowded tactical query must not consume all retrieval capacity.
    # Keep nodes from the same revision and expose no candidate action bonuses.
    lanes = [main["nodes"]]
    if items and type(main.get("version")) is int:
        try:
            snap = game_knowledge.snapshot("minecraft", version=main["version"])
            if snap.get("digest") == main.get("digest"):
                available = [
                    n
                    for n in snap["nodes"].values()
                    if any(t in n["condition"] for t in items.split() if len(t) > 1)
                ]
                lanes.append(strategy53.rank(available, items, 4))
        except (OSError, ValueError, KeyError):
            pass
    extra = game_knowledge.context("minecraft", query=mission)
    if main.get("digest") == extra.get("digest"):
        lanes.append(extra.get("nodes", []))
    out = []
    for i in range(4):
        for lane in lanes:
            if len(lane) > i and not any(q.get("id") == lane[i].get("id") for q in out):
                out.append({k: v for k, v in lane[i].items() if k in main["nodes"][0]})
    return dict(main, nodes=out[:9])
