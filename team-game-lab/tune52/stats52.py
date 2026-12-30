"""Read server statistics for the same role across two saves. Never edit the world."""

import json
import sys
from pathlib import Path
from collections import Counter


def compare(base, server, role):
    uuid = next(
        a["uuid"]
        for a in json.loads((server / "usercache.json").read_text())
        if a["name"] == role
    )
    f = Path("players") / "stats" / (uuid + ".json")
    prior = json.loads((base / f).read_text())["stats"]
    current = json.loads((server / "world" / f).read_text())["stats"]
    results = {}
    for k in (
        "custom",
        "picked_up",
        "dropped",
        "crafted",
        "mined",
        "killed",
        "killed_by",
        "broken",
        "used",
    ):
        key = "minecraft:" + k
        changes = Counter(current.get(key, {})) - Counter(prior.get(key, {}))
        if changes:
            results[k] = {a.removeprefix("minecraft:"): b for a, b in changes.items()}
    return results


if __name__ == "__main__":
    print(
        json.dumps(
            compare(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]),
            ensure_ascii=False,
        )
    )
