"""Fresh, non-inventory requests. No online dispatch."""

from records49 import read, T
from score49 import save
from pathlib import Path
import cv2
import numpy as np
import os
from context50 import PanelMatcher
from match50 import Matcher
from vision49 import regions, describe

X = Path(os.environ["X"])


def main():
    events = read(X / "events.jsonl")
    p = PanelMatcher(X)
    plain = Matcher(X / "support-1.npz")
    labels = sorted(set(p.labels))
    groups = {
        "new_field": [
            X / "frames" / e["file"]
            for e in events
            if e["op"] == "battle" and e["phase"] in ("explore", "evidence")
        ],
        "drag_games": [
            Path(r["path"])
            for r in read(T / "manifest.jsonl")
            if r["split"] == "test" and r["game"] in ("chess", "dock", "harbor")
        ],
    }
    out = []
    for group, paths in groups.items():
        old = new = 0
        for path in paths:
            im = cv2.imread(str(path))
            boxes = regions(im)
            if not len(boxes):
                continue
            xy, rgb, _ = describe(im, np.empty((0, 3), "f"), boxes=boxes)
            old += int((plain.predict(rgb, labels).max(0) > 0).sum())
            new += sum(
                v is not None for v in p.locate(im, boxes, xy, rgb, labels).values()
            )
        out.append(
            dict(
                group=group,
                frames=len(paths),
                queries=len(paths) * len(labels),
                plain=old,
                neighborhood=new,
            )
        )
    save(X / "heldout.csv", out)


if __name__ == "__main__":
    main()
