"""只读历史 Lumine2 浏览器操作。逐步计分，不是独立盲测或通关率。

只取带模型回执的记录。排除示范、离线复放以及从 raw 二次精选的样本。
早期提示可能含光标数值或按键提示，不宜与无坐标新模型直接比较。
training_overlap 区分确认重复与可能重叠的底图。
source 与 detail.receipt 分别指原图和回执，相对 home 或工作区。
"""

from hashlib import sha256
import json
from pathlib import Path
import re


HOME = Path.home()
TRAIN = HOME / ".dsh/team-game/training"
WORK = Path(__file__).resolve().parent.parent
GAMES = {"lights", "runner", "mine", "coord", "target", "dock"}
COUNTER = {"lights": "LIT", "mine": "SAFE", "coord": "HITS", "target": "SCORE"}
CHECK = {
    "lights": "lights_reduced",
    "runner": "automatic_distance",
    "mine": "safe_reveal",
    "coord": "dot_hit",
    "target": "target_hit",
    "dock": "docked",
}


def _rows(path):
    if path.is_file() and not path.is_symlink():
        with path.open("rb") as f:
            for line in f:
                if line.strip():
                    yield json.loads(line)


def _digest(path):
    if not path.is_symlink() and path.is_file():
        return sha256(path.read_bytes()).hexdigest()


def _training_images():
    # These are hashes of encoded PNG files, not perceptual similarity matches.
    seen = set()
    for name in ("real28", "scale28"):
        path = WORK / name / "manifest.json"
        if path.is_file():
            for r in json.loads(path.read_bytes()):
                if r.get("split") == "train" and r.get("kind") == "native":
                    digest = Path(r["frame"]).stem
                    if re.fullmatch("[a-f0-9]{64}", digest):
                        seen.add(digest)
    for r in _rows(TRAIN / "batch01/train.jsonl"):
        for rel in r.get("images", ()):
            if re.fullmatch(r"[a-z]+-[a-f0-9]+/\d+\.png", rel):
                seen.add(_digest(TRAIN / "batch01" / rel))
    return seen


def _sessions():
    # Only live/ in batch01 contains model trials; the adjacent folders are teachers.
    for path in sorted((TRAIN / "batch01/live").glob("*/attempts.jsonl")):
        if re.fullmatch(r"[a-z]+-[a-f0-9]{12}", path.parent.name):
            yield path, "batch01", "adaptive"
    for name in ("real28", "scale28"):
        for path in sorted((WORK / name).glob("*/capture.jsonl")):
            folder = path.parent.name
            if name == "real28" and re.fullmatch(r"episode-21683-[0-7]", folder):
                yield path, name, "base"
            match = re.fullmatch(
                r"check-(lights|coord|mine)-(base|held|full|all_actions)-\d+", folder
            )
            if match:
                yield path, name, match[2]
    for name in ("lora1", "autoresearch"):
        yield TRAIN / name / "matches.jsonl", name, None
    runs = TRAIN / "autoresearch/ongoing/runs"
    for folder in sorted(runs.glob("[0-9]*")):
        if folder.name.isdigit():
            yield folder / "capture.jsonl", "research", "base"
            yield folder / "live.jsonl", "research", None
    # In each sampling session the non-raw capture.jsonl is a filtered copy.
    for path in sorted(runs.glob("sample-*/raw/capture.jsonl")):
        if not re.fullmatch(r"sample-\d+", path.parents[1].name):
            continue
        policy = path.parents[1] / "policy.json"
        variant = "unspecified"
        if policy.is_file():
            variant = (
                "conservative"
                if json.loads(policy.read_bytes()).get("adapter")
                else "base"
            )
        yield path, "sampled", variant


def _relative(path):
    if path.is_relative_to(TRAIN):
        return path.relative_to(HOME).as_posix()
    return "live/" + path.relative_to(WORK).as_posix()


def _behavior(mouse, frames):
    if not mouse or len(frames) != 6:
        return "unparsed"
    motion = bool(mouse["dx"] or mouse["dy"])
    keys = {key for frame in frames for key in frame}
    if keys.intersection({"LB", "MB", "RB"}):
        return "move_and_button" if motion else "mouse_button"
    if keys:
        return "move_and_key" if motion else "keyboard"
    if mouse.get("wheel"):
        return "wheel"
    return "move" if motion else "idle"


def _score(game, state):
    if isinstance(state, dict):
        return state.get("score")
    m = re.search(r"\b" + COUNTER[game] + r"\s+(\d+)", state)
    return int(m[1]) if m else None


def _outcome(game, before, after, applied, boom, click):
    # An intermediate move with no score change has no independent correctness label.
    if boom:
        return "fail", "mine_triggered"
    if game == "runner":
        return "observed", "automatic_distance"
    if not applied:
        return "observed", "no_input_applied"
    if before is None or after is None:
        return "observed", "score_unavailable"
    gain = before - after if game == "lights" else after - before
    if gain > 0:
        return "pass", "score_improved"
    if gain < 0:
        return "fail", "score_worsened"
    if click and game in ("coord", "target"):
        return "fail", "click_without_hit"
    return "observed", "unchanged_score"


def _read(path, experiment, variant, seen):
    previous = {}
    batch = experiment == "batch01"
    for number, row in enumerate(_rows(path), 1):
        game, step = row["game"], row["step"]
        if game not in GAMES or type(step) is not int or step < 0:
            continue
        arm = "adaptive" if batch else row["arm"]
        if arm not in {
            "adaptive",
            "base",
            "candidate",
            "collect",
            "fast",
            "original",
            "lora",
            "conservative",
            "merged",
        }:
            continue
        if batch:
            before, after = row["before"], row["after"]
            applied = row["sent"]
            behavior = _behavior(row["mouse"], row["keys"])
            clicked = bool((row["command"] or {}).get("click"))
            prefix = ""
        else:
            result = row["result"]
            if not result.get("raw"):
                continue
            action = result.get("action") or {}
            behavior = _behavior(action.get("mouse"), action.get("keys_33ms", []))
            proof = row.get("proof", row)
            before, after = proof["before"], proof["after"]
            events = proof["applied"] if "proof" in row else row["sent"]
            applied, clicked = bool(events), "LB" in events
            prefix = f"{arm}/{game}/" if "proof" in row else f"matches/{game}/{arm}/"
        frame, next_frame = prefix + str(step) + ".png", prefix + str(step + 1) + ".png"
        if row["frame"] != frame:
            raise ValueError("Unexpected frame reference")
        if batch or "proof" in row:
            if row["next_frame" if batch else "after"] != next_frame:
                raise ValueError("Unexpected next frame")
        key = (arm, game)
        if previous.get(key, (0, before)) != (step, before):
            raise ValueError("Broken score history")
        previous[key] = (step + 1, after)
        source = path.parent / frame
        digest = _digest(source)
        following = path.parent / next_frame
        if not digest or not following.is_file():
            continue
        if not batch and row["sha"] != digest:
            raise ValueError("Input image differs from the original capture")
        start, end = _score(game, before), _score(game, after)
        boom = game == "mine" and not batch and "BOOM" in after
        outcome, reason = _outcome(game, start, end, applied, boom, clicked)
        detail = dict(
            model="Lumine2",
            experiment=experiment,
            variant=variant or arm,
            mode="Adaptive Thinking" if batch else "Instant",
            receipt=_relative(path),
            line=number,
            step=step,
            next_frame=_relative(following),
            behavior=behavior,
            sent=applied,
            check=CHECK[game],
            reason=reason,
            score_before=start,
            score_after=end,
            cursor_in_prompt="鼠标位置" in row.get("prompt", "")
            or "指针像素位置" in row.get("goal", ""),
            training_overlap="confirmed_frame" if digest in seen else "possible",
            independent=False,
        )
        if not batch:
            detail.update(seed=row["seed"], ignored=bool(proof["ignored"]))
        if game == "mine":
            detail["boom"] = boom
        if game == "runner":
            detail["done"] = after["done"]
        if experiment == "sampled":
            detail["temperature"] = result["temperature"]
        rel = _relative(source)
        yield dict(
            domain="arcade",
            scenario=game,
            kind="trace",
            source=rel,
            id="arcade-" + sha256(rel.encode()).hexdigest()[:24],
            digest=digest,
            outcome=outcome,
            detail=detail,
        )


def collect():
    """Stream verified historical steps, including unchanged frames and invalid outputs."""
    seen = _training_images()
    for path, experiment, variant in _sessions():
        yield from _read(path, experiment, variant, seen)


if __name__ == "__main__":
    for record in collect():
        print(json.dumps(record, ensure_ascii=False))
