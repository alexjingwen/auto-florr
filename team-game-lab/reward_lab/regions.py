"""Join verified offline annotations by content digest. Never pass labels into a prompt."""

from functools import lru_cache
import hashlib, json
from pathlib import Path


@lru_cache(maxsize=1)
def _load():
    path = Path(__file__).with_name("regions.json")
    return json.loads(path.read_text()) if path.is_file() else {}


def region_for(row):
    if row.get("group") not in ("panel", "menu"):
        return None
    return row.get("region") or _load().get(row.get("sha256"))


def export(manifest, panels, menus):
    from reward import single_click, parse_action, reward

    index = {r["key"]: r for r in map(json.loads, panels.read_text().splitlines())}
    synthetic = {Path(r["frame"]).name: r for r in json.loads(menus.read_text())}
    result = {}
    for r in json.loads(manifest.read_text()):
        if r["group"] not in ("panel", "menu") or not single_click(
            parse_action(r["action"])
        ):
            continue
        frame = Path(r["frame"])
        if hashlib.sha256(frame.read_bytes()).hexdigest() != r["sha256"]:
            raise ValueError("frame changed")
        if r["group"] == "panel":
            source = index[r["source"]]
            region = {k: source[k] for k in ("origin", "box", "others")}
        else:
            src = synthetic[frame.name]
            if (
                src["goal"] != r["goal"]
                or Path(src["frame"]).resolve() != frame.resolve()
            ):
                raise ValueError("mismatched click")
            x, y, w, h, u, v = src["truth"]
            region = dict(origin=[u, v], box=[x, y, x + w - 1, y + h - 1])
        if reward(r["action"], r["action"], region=region) != 1:
            raise ValueError("reference missed")
        if result.setdefault(r["sha256"], region) != region:
            raise ValueError("conflicting click records")
    return result


if __name__ == "__main__":
    import sys

    data = export(*map(Path, sys.argv[1:4]))
    Path(sys.argv[4]).write_text(json.dumps(data))
    print(len(data), "labeled clicks")
