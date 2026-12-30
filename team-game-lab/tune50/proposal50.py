"""Generate an unlocated planner exemplar from a previous real talent page."""

from pathlib import Path
import cv2
import os
import json
from node50 import choose


def main():
    folder = Path(os.environ["X"])
    events = (
        json.loads(line) for line in (folder / "events.jsonl").read_text().splitlines()
    )
    first = next(
        e for e in events if e["op"] == "navigated" and e.get("panel") == "talents"
    )
    result, tile = choose(cv2.imread(str(folder / "frames" / first["file"])))
    if tile is None:
        return
    if not cv2.imwrite(str(folder / "candidate.png"), tile):
        raise OSError("exemplar")
    (folder / "candidate.json").write_text(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
