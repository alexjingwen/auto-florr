#!/usr/bin/env python3
"""Minecraft 后台玩每轮统计：落盘 JSONL + 累计脱困次数/位移 + 重启恢复。

每跑完一轮由 webui_server 调用 record() 追加一行；服务重启时 load() 恢复累计值，
保证「每次跑完自动统计脱困次数和位移」长期生效且不因重启丢失。
"""
from collections import deque
import json
import math
from pathlib import Path


def _rows(path):
    """单行损坏不影响后续记录，也不把非数值计入总数。"""
    try:
        with Path(path).open("rb") as source:
            for line in source:
                try:
                    row = json.loads(line)
                    if not isinstance(row, dict):
                        continue
                    escapes, travel = row["escapes"], row["travel"]
                    if (type(escapes) is int and escapes >= 0
                            and type(travel) in (int, float) and math.isfinite(travel) and travel >= 0):
                        yield row
                except (ValueError, KeyError, OverflowError):
                    continue
    except OSError:
        return


def load(path, stats):
    """从 JSONL 恢复累计轮次、脱困次数和位移。"""
    rounds, esc, travel = 0, 0, 0.0
    for row in _rows(path):
        rounds += 1
        esc += row["escapes"]
        travel += row["travel"]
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
    stats["totalEscapes"] = int(stats.get("totalEscapes", 0)) + int(row["escapes"])
    stats["totalTravel"] = round(float(stats.get("totalTravel", 0.0)) + float(row["travel"]), 2)
    try:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a+b") as f:
            # 进程中断可能留下无换行的半条记录，不能把新记录粘在其后。
            if f.tell():
                f.seek(-1, 2)
                if f.read(1) != b"\n":
                    f.write(b"\n")
            f.write((json.dumps(row, ensure_ascii=False) + "\n").encode())
    except OSError:
        pass
    return row


def recent(path, limit=20):
    """读取最近 limit 轮明细。"""
    try:
        n = max(1, min(int(limit), 200))
    except (ValueError, TypeError, OverflowError):
        return []
    return list(deque(_rows(path), maxlen=n))
