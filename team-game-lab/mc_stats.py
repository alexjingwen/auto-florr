#!/usr/bin/env python3
"""Minecraft 后台玩每轮统计：落盘 JSONL + 累计脱困次数/位移 + 重启恢复。

每跑完一轮由 webui_server 调用 record() 追加一行；服务重启时 load() 恢复累计值，
保证「每次跑完自动统计脱困次数和位移」长期生效且不因重启丢失。
"""
import json
from pathlib import Path


MODEL_METRICS = ("model", "actualModels", "policy", "viewModes", "modelActions", "nonEmpty", "stale",
                 "ageP95Ms", "error")


def load(path, stats):
    """从 JSONL 恢复累计轮次 / 脱困次数 / 位移，返回更新后的 stats。"""
    rounds, esc, travel = 0, 0, 0.0
    try:
        p = Path(path)
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                r = json.loads(line)
                rounds += 1
                esc += int(r.get("escapes") or 0)
                travel += float(r.get("travel") or 0)
    except (OSError, ValueError, TypeError):
        pass
    stats["rounds"] = rounds
    stats["totalEscapes"] = esc
    stats["totalTravel"] = round(travel, 2)
    return stats


def record(path, stats, ts, rc):
    """每轮跑完追加一行统计并累加累计值；文件异常不影响主流程。"""
    row = {
        "ts": ts, "round": stats["rounds"], "steps": stats["steps"],
        "parseOk": stats["parseOk"], "commandsSent": stats["commandsSent"],
        "escapes": stats["escapes"], "travel": stats["travel"], "rc": rc,
    }
    row.update({key: stats[key] for key in MODEL_METRICS if key in stats})
    stats["totalEscapes"] = int(stats.get("totalEscapes", 0)) + int(row["escapes"])
    stats["totalTravel"] = round(float(stats.get("totalTravel", 0.0)) + float(row["travel"]), 2)
    try:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass
    return row


def recent(path, limit=20):
    """读取最近 limit 轮明细。"""
    out = []
    try:
        p = Path(path)
        if p.exists():
            n = max(1, min(int(limit), 200))
            for line in p.read_text(encoding="utf-8").splitlines()[-n:]:
                if line.strip():
                    out.append(json.loads(line))
    except (OSError, ValueError, TypeError):
        pass
    return out
