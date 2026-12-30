"""Verify the deployed worker against captured raw frames and all action fields."""

from pathlib import Path
import json, hashlib, statistics, sys
from dataset46 import records, T


def check(tag, run):
    root = Path.home() / ".dsh/team-game/training/general44"
    assert (root / "policy.safetensors").read_bytes() == (
        T / (tag + ".safetensors")
    ).read_bytes()
    rows = list(records(run))
    assert {r["game"] for r in rows} == {"target", "mine", "dock", "lights", "runner"}
    for r in rows:
        assert (
            r["diagnostics"]["reader"] == tag + "+local"
            and r["goal"] == r["actor_prompt"]
        )
        assert (
            r["model"]
            == hashlib.sha256((root / "policy.safetensors").read_bytes()).hexdigest()
        )
    print(
        len(rows),
        "decisions",
        sum(r["empty"] for r in rows),
        "idle",
        sum(r["sent"] for r in rows),
        "sent",
    )
    from run44 import model, parse_action
    from precision44 import Precision
    from learn44 import Candidate
    import cv2
    from florr_actor import draw_cursor

    m = model()
    a = Candidate(m, [tag])
    v = Precision(m)
    matches = 0
    with (T / (run + "-parity.jsonl")).open("w") as f:
        for r in rows:
            im = cv2.imread(str(T / run / "frames" / r["before"]))
            marked = im.copy()
            draw_cursor(marked, r["cursor"])
            action = parse_action(a.decode(*v.features(im, marked), r["goal"])[tag])
            ok = action == r["action"]
            matches += ok
            print(json.dumps(dict(id=r["id"], equal=ok, decoded=action)), file=f)
    print("exact", matches, len(rows))
    for key in ["actor_s", "elapsed_s", "plan_s"]:
        print(key, statistics.median(r[key] for r in rows))


if __name__ == "__main__":
    check(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "run3")
