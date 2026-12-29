"""独立多轮试场，使用同一批随机起始局，统计真实得分变化。"""

from collections import Counter
import json, sys, statistics
from env38 import D, SOURCE, HERE
import multi36
from data38 import read, digest
import cv2


def groups(version):
    return [[g, 24 if j < 5 else 22, 380981 + j] for j, g in enumerate(multi36.GAMES)]


def run(versions):
    multi36.DEST = D / "multi"
    multi36.HERE = SOURCE / "research36"
    multi36.groups = groups
    if versions:
        multi36.play(versions)
    else:
        stats = {}
        for tag in ("after", "isolated", "votes", "test", "verified", "conditional"):
            if tag in ("test", "verified", "conditional"):
                from ocr38 import groups as heldout

                multi36.groups = heldout
            else:
                multi36.groups = groups
            rows = read(multi36.DEST / tag / "scores.jsonl")
            summary = multi36.summary(tag)
            assert len(rows) == 296
            for r in rows:
                assert bool(r["hit"]) == (
                    bool(r["sent"])
                    and r["after"]["status"] == "success"
                    and int(r["after"]["score"]) - int(r["before"]["score"]) == 1
                    and r["after"]["method"]
                    == ("drag" if r["game"] == "dock" else "click")
                )
                if r["negative"]:
                    assert not r["hit"]
            ref = multi36.DEST / (
                "test" if tag in ("test", "verified", "conditional") else "after"
            )
            control = read(ref / "scores.jsonl")
            first = 0
            changed = {}
            for a, b in zip(control, rows, strict=True):
                assert tuple(a[k] for k in ("key", "goal", "negative")) == tuple(
                    b[k] for k in ("key", "goal", "negative")
                )
                assert (
                    b["before"]["goal"] == b["goal"]
                    and b["before"]["round"] == str(b["i"]) == b["after"]["round"]
                )
                if b["i"] == 0:
                    assert (a["x"], a["y"]) == (b["x"], b["y"])
                    name = b["key"] + ".png"
                    one, two = ref / name, multi36.DEST / tag / name
                    if digest(one) == digest(two):
                        first += 1
                    else:
                        err = cv2.absdiff(
                            cv2.imread(str(one)), cv2.imread(str(two))
                        ).max(axis=2)
                        changed[b["game"]] = dict(
                            pixels=int((err > 0).sum()),
                            gt10=int((err > 10).sum()),
                            max=int(err.max()),
                        )
            stats[tag] = dict(
                first_identical=first,
                first_differences=changed,
                summary=summary,
                reasons=Counter(r["cmd"]["diagnostics"]["reason"] for r in rows),
                act=sum(not r["negative"] for r in rows),
                wait=sum(r["negative"] for r in rows),
                unwanted=sum(r["sent"] and r["negative"] for r in rows),
                rejected=sum(bool(r["cmd"]["act"]) and not r["sent"] for r in rows),
                sent_bad=sum(bool(r["sent"]) and not r["hit"] for r in rows),
                active_wrong=sum(
                    not r["negative"] and r["sent"] and not r["hit"] for r in rows
                ),
                median_ms=round(statistics.median(r["ms"] for r in rows), 1),
                p95_ms=round(sorted(r["ms"] for r in rows)[int(0.95 * len(rows))], 1),
                mean_ms=round(sum(r["ms"] for r in rows) / len(rows), 1),
            )
            print(tag, summary["total"], stats[tag]["mean_ms"])
        (HERE / "panels38.json").write_text(json.dumps(stats, indent=2) + "\n")


if __name__ == "__main__":
    run(sys.argv[1:])
