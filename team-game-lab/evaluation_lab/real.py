"""Re-run the same native worker on archived game frames. No dispatch."""

import hashlib, json, re
from pathlib import Path
from run import HERE, owned_infer, team_vision
from lumine_protocol import parse_action

GOALS = {
    "runner": "用上下方向键避开障碍。只按一次键。",
    "lights": "用方向键移动蓝框，亮灯时按空格关灯。只按一次键。",
    "mine": "点击安全格子避开地雷。移动并单击一次。",
    "coord": "向青色圆点移动并单击。",
    "target": "点击圆形目标。移动并单击一次。",
    "dock": "从飞船中心按住左键拖向港口。",
    "mc": "向正前方的树木移动直到准星对准树干。",
}


def build(dest):
    import cv2, florr_actor

    root = HERE.parent / "scale28"
    manifest = json.loads((root / "full.json").read_text())
    rows = [r for r in manifest if r["split"] == "valid"] + json.loads(
        (root / "reserve.json").read_text()
    )
    train = {r[k] for r in manifest if r["split"] == "train" for k in ("digest", "end")}
    seen = set()
    for i, r in enumerate(rows):
        frame = Path(r["frame"])
        image = cv2.imread(str(frame))
        digest = hashlib.sha256(
            cv2.cvtColor(image, cv2.COLOR_BGR2RGB).tobytes()
        ).hexdigest()
        if digest in train or digest in seen:
            raise ValueError("reused frame")
        seen.add(digest)
        game = r["game"]
        if game == "florr":
            goal = (
                "将白色鼠标指针移入「"
                + re.search("「(开始|继续|确定)」", r["goal"])[1]
                + "」按钮。先移动，指针进入后再单击。"
            )
        else:
            goal = GOALS[game]
            # Draw the recorded starting pointer, never the action endpoint.
            current = re.search(r"\[(\d+), *(\d+)\]", r["goal"])
            if current:
                florr_actor.draw_cursor(image, tuple(map(int, current.groups())))
        if re.search(r"[0-9]", goal):
            raise ValueError("numeric prompt")
        reference = team_vision.packet(parse_action(r["action"]))
        if reference is None:
            raise ValueError("invalid reference")
        target = dest / f"{i}.png"
        if not cv2.imwrite(str(target), image):
            raise IOError(target)
        yield dict(
            id=i,
            game=game,
            goal=goal,
            digest=hashlib.sha256(target.read_bytes()).hexdigest(),
            original_rgb=digest,
            reference=reference,
        )


def run():
    dest = HERE / "records" / "real"
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    master = dest / "cases.jsonl"
    if not master.exists():
        cases = list(build(dest))
        master.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in cases)
        )
    cases = list(map(json.loads, master.read_text().splitlines()))
    log = dest / "results.jsonl"
    previous = (
        list(map(json.loads, log.read_text().splitlines())) if log.is_file() else []
    )
    if [r["digest"] for r in previous] != [r["digest"] for r in cases[: len(previous)]]:
        raise ValueError("resume mismatch")
    with log.open("a") as f:
        for i in range(len(previous), len(cases)):
            row = cases[i]
            frame = dest / f"{i}.png"
            if hashlib.sha256(frame.read_bytes()).hexdigest() != row["digest"]:
                raise ValueError("frame mismatch")
            cmd = owned_infer(frame, row["goal"], i)
            print(json.dumps(dict(digest=row["digest"], cmd=cmd)), file=f, flush=True)
            print(i, row["game"], compare(cmd, row["reference"]), flush=True)


def compare(cmd, ref):
    if cmd is None:
        return "invalid"
    if not (cmd["dx"] or cmd["dy"] or cmd.get("wheel") or any(cmd["keys"])):
        return "idle"

    def keys(a):
        return {k for part in a["keys"] for k in part}

    if keys(cmd) != keys(ref) or cmd.get("wheel", 0) != ref.get("wheel", 0):
        return "keys"
    if "LB" in keys(ref) and sum("LB" in part for part in ref["keys"]) >= 2:
        if not any(
            "LB" in a and "LB" in b for a, b in zip(cmd["keys"], cmd["keys"][1:])
        ):
            return "hold"
    if ref["dx"] or ref["dy"] or keys(ref) & {"LB", "RB", "MB"}:
        if sum((cmd[k] - ref[k]) ** 2 for k in ("dx", "dy")) > 20**2:
            return "distance"
    elif cmd["dx"] or cmd["dy"]:
        return "extra_motion"
    return "match"


def collect():
    root = HERE / "records" / "real"
    if not (root / "results.jsonl").is_file():
        return
    rows = list(map(json.loads, (root / "cases.jsonl").read_text().splitlines()))
    predictions = list(
        map(json.loads, (root / "results.jsonl").read_text().splitlines())
    )
    if len(predictions) != len(rows):
        raise ValueError("incomplete replay")
    for case, out in zip(rows, predictions):
        if out["digest"] != case["digest"]:
            raise ValueError("replay mismatch")
        result = compare(out["cmd"], case["reference"])
        idx = case["id"]
        yield dict(
            id=f"real-{idx}",
            domain="reference",
            scenario=case["game"],
            kind="reference_match",
            source=f"records/real/{idx}.png",
            digest=case["digest"],
            outcome="pass" if result == "match" else "fail",
            detail=dict(
                model="Lumine2-Instant",
                training_overlap="development",
                reason=result,
                goal=case["goal"],
                reference=case["reference"],
                packet=out["cmd"],
                original_rgb=case["original_rgb"],
            ),
        )


if __name__ == "__main__":
    run()
