"""核查原始训练和验证缓存的像素重合。运行 python overlap.py old、new、final 或 both。

只读原始回合缓存，不导入模型或加载增强、测试集。正例按上一期 fit.py 的
字形筛选与动作端点匹配规则统计。每个拖拽有起点和终点两个正例。
"""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path

import numpy as np


HERE = Path(__file__).resolve().parent
OLD = ("oldtrain", "oldvariety", "train", "more")
TRAIN = {base + i for base in (3300, 4010, 9100, 9500, 9800) for i in (1, 2, 3)}
VALID = {base + i for base in (3500, 4400, 9300, 9600, 9900) for i in (1, 2, 3)}


def fraction(count, total):
    return {
        "count": count,
        "total": total,
        "percent": round(100 * count / total, 2) if total else None,
    }


def repeats(counts):
    n = sum(counts.values())
    return {"unique": len(counts), "repeated": fraction(n - len(counts), n)}


class Split:
    def __init__(self):
        self.frames = Counter()
        self.candidates = Counter()
        self.positive = Counter()
        self.words = defaultdict(Counter)
        self.hits = []
        self.endpoints = Counter()

    def record(self, digest, points, tiles, coords):
        self.frames[digest] += 1
        matched = {name: [] for name in points}
        for tile, (x, y, _) in zip(tiles, coords):
            key = sha256(tile.tobytes()).digest()
            self.candidates[key] += 1
            if not points:
                continue
            ink = tile[:, :, 0] > 120
            if (
                ink[:, 10:30].mean() > 0.75
                and np.count_nonzero(ink[:, :-1] != ink[:, 1:]) < 90
            ):
                continue
            for name, (u, v) in points.items():
                if abs(x - u) < 8 and abs(y - v) < 8:
                    self.positive[key] += 1
                    self.words[name][key] += 1
                    matched[name].append(key)
        if points:
            self.hits.append(matched)
            self.endpoints.update(len(items) for items in matched.values())

    def summary(self):
        return {
            "frames": repeats(self.frames),
            "scored_frames": len(self.hits),
            "unmatched_endpoints": self.endpoints[0],
            "ambiguous_endpoints": sum(n for k, n in self.endpoints.items() if k > 1),
            "all_candidates": repeats(self.candidates),
            "positive_tiles": repeats(self.positive),
            "by_word": {word: repeats(c) for word, c in sorted(self.words.items())},
        }

    def overlap(self, seen):
        shared = self.positive.keys() & seen.keys()
        unseen = sum(
            all(
                matches and all(key not in seen for key in matches)
                for matches in hit.values()
            )
            for hit in self.hits
        )
        return {
            "shared_positive_tiles": fraction(
                sum(self.positive[h] for h in shared), sum(self.positive.values())
            ),
            "shared_distinct_positive_tiles": len(shared),
            "unseen_distinct_positive_tiles": len(self.positive) - len(shared),
            "scored_frames_all_endpoints_unseen": fraction(unseen, len(self.hits)),
        }


def audit(mode, old_root, root):
    train, val = Split(), Split()
    files = [(old_root / f"{n}.npz", None) for n in OLD]
    if mode == "old":
        files.append((old_root / "wide.npz", None))
    else:
        files += [(root / f"{n}.npz", train) for n in ("batch1", "batch2")]
        files.append((root / "validation.npz", val))
        if mode == "final":
            files.extend(
                [
                    (root / "batch3.npz", train),
                    (root / "calibration.npz", val),
                    (root / "batch4.npz", train),
                    (root / "challenge.npz", val),
                ]
            )
    for path, split in files:
        with np.load(path, allow_pickle=False) as data:
            t, p = data["tiles"], data["coords"]
            if (
                t.dtype != np.uint8
                or t.shape[1:] != (20, 40, 2)
                or p.shape != (len(t), 3)
            ):
                raise ValueError(f"{path.name} 裁片或位置数组格式异常")
            for seed, k, _, points, i, j, digest in json.loads(str(data["records"])):
                if not 0 <= i <= j <= len(t):
                    raise ValueError(f"{k} 的裁片索引越界")
                dst = split
                if dst is None:
                    if seed not in TRAIN | VALID:
                        raise ValueError(f"{k} 的原始种子未分组")
                    if seed in VALID and mode in ("new", "final"):
                        continue
                    dst = train if seed in TRAIN else val
                dst.record(digest, points, t[i:j], p[i:j])
    return {
        "files": [p.name for p, _ in files],
        "train": train.summary(),
        "validation": val.summary(),
        "shared_distinct_frames": len(train.frames.keys() & val.frames.keys()),
        "validation_vs_train_positive": val.overlap(train.positive),
        "validation_vs_any_train_candidate": val.overlap(train.candidates),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode", choices=("old", "new", "both", "final"), nargs="?", default="old"
    )
    parser.add_argument("--old-root", type=Path)
    parser.add_argument("--root", type=Path, default=HERE)
    args = parser.parse_args()
    old_root = args.old_root or HERE.parent / "link31"
    if not args.old_root and not (old_root / "oldtrain.npz").is_file():
        old_root = HERE.parent / "word_lab"
    modes = ("old", "new") if args.mode == "both" else (args.mode,)
    try:
        reports = {m: audit(m, old_root, args.root) for m in modes}
    except (OSError, ValueError, KeyError) as err:
        parser.error(str(err))
    print(json.dumps(reports, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
