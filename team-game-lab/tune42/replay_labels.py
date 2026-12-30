"""Offline-only Florr box labels. Reject pixels repeated in the browser regression set."""

import hashlib, json, sys, os
from pathlib import Path
import cv2

sys.path.insert(0, os.environ.get("DIR", str(Path(__file__).resolve().parents[1])))
import florr_actor, florr_status


def digest(img):
    if img is None:
        raise ValueError("unreadable image")
    return hashlib.sha256(img).digest()


def extract(records, frames):
    seen = {digest(cv2.imread(str(p))) for p in frames.glob("*.png")}
    if not seen:
        raise ValueError("regression frames missing")
    cutoff = records[-24]["stamp"]
    rows = []
    for r in records:
        if r["stamp"] >= cutoff:
            continue
        f = r["file"]
        img = cv2.imread(f)
        g = r["label"]
        st = florr_status.classify(f)
        task = {"确定": "ack", "开始": "enter", "继续": "recover"}[g]
        box = florr_actor.named_control(img, task, st, g)
        if box and digest(img) not in seen:
            name, x, y, w, h = box
            rows.append(dict(file=f, box=[x, y, x + w - 1, y + h - 1], label=name))
    return rows


if __name__ == "__main__":
    rows = extract(json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2]))
    Path("florr_train.json").write_text(json.dumps(rows))
    print(len(rows), "training boxes")
