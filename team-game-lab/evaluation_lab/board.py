"""Read-only, post-run evidence from Link29. No model or browser imports.

These are historical trials of the frozen Link29 visual action head. The
scores do not measure a current menu reader. Count chess positions by
detail["position"], not by screenshot or gesture. The gesture and capture
goal were prescribed; this was not autonomous chess.

The frozen run fingerprints below bind scores.jsonl bytes and the ordered
binary SHA-256 digests of the pre-action PNG files. They cover failures too.
Before freezing, decoded RGB SHA-256 was compared against train, blank,
chess_full, chess_check, ground_check, pilot, probe2, chess_train,
chess_pilot and the Florr inputs in florr.json (1,053 unique images).
Only the four mine frames listed below overlapped. To repeat the pixel
check use SHA-256 of Image.open(path).convert("RGB").tobytes() per frame.
The independent chess.js checks are board/check_runs.mjs for each renderer
and board/verify_line.mjs for the continuous line, passing scores.jsonl.

Raw captures and receipts are local only. Place the original archive beside
this directory as link29/ or visual_actions/ in the published project.
"""

import hashlib
import json
from pathlib import Path
import re


MODEL = "faf3fb9c9082ff9dc4749d64c9f99f037e51e0262b3a27b50d2cabc1ed74d033"
RUNS = {
    "chess_test": (
        "test_live",
        "87a1a2b3d75f0658b5099153cf6d8f3d4197951240e8b533e90a6587dfbc09a9",
    ),
    "ground_test": (
        "ground_test",
        "7334052fa673230fbe6edbc50f2da934c3feaff5be36ec66d44547cef5b7665d",
    ),
    "line_test": (
        "line_test",
        "5d83f3c3e81335182048eb6fb6117bcc25a31f190ecfb48636215126396cff47",
    ),
    "games_test": (
        "test_games",
        "75d6bba3b60b445b49a8025e05dfc73dcf5593a69519d62969bc9675758cab33",
    ),
}
OVERLAP = {"mine-831-0", "mine-831-1", "mine-831-4", "mine-831-9"}


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _records(root, run):
    log, fingerprint = RUNS[run]
    lines = (root / (log + ".log")).read_text().splitlines()
    _require("model digest " + MODEL in lines, "Unverified Link29 model: " + run)
    raw = (root / run / "scores.jsonl").read_bytes()
    signature = hashlib.sha256(raw)
    rows = {}
    for line in raw.splitlines():
        row = json.loads(line)
        key = row["key"]
        _require(
            re.fullmatch(r"[a-z]+-\d+-\d+", key) and key not in rows,
            "Invalid trial key",
        )
        _require(row["op"] == "result", "Missing browser result")
        image = root / run / (key + ".png")
        digest = hashlib.sha256(image.read_bytes()).digest()
        signature.update(digest)
        rows[key] = row, digest.hex()
    _require(
        signature.hexdigest() == fingerprint, "Archive differs from audited run: " + run
    )
    return rows


def _positions(root):
    puzzles = json.loads((root / "board/puzzles.json").read_bytes())
    line = json.loads((root / "board/line.json").read_bytes())
    _require(len(puzzles) == 520 and len(line) == 5, "Incomplete chess archive")
    groups = {p["group"] for p in puzzles[:440]}
    for i, p in enumerate(puzzles):
        split = "train" if i < 380 else "validation" if i < 440 else "test"
        _require(p["split"] == split, "Puzzle split mismatch")
        if split == "test":
            _require(p["group"] not in groups, "Overlapping chess game")
    layouts = {p["fen"].split()[0] for p in puzzles + line}
    _require(len(layouts) == len(puzzles) + len(line), "Repeated chess layout")
    for a, b in zip(line, line[1:]):
        _require(a["nextFen"] == b["fen"], "Discontinuous chess line")
    return puzzles, line


def _chess(run, row, puzzles, line, detail):
    board = {"chess_test": "canvas", "ground_test": "ground", "line_test": "line"}[run]
    i = row["i"]
    continuous = board == "line"
    _require(
        0 <= i < len(line) if continuous else 440 <= i < 520, "Not a held-out position"
    )
    case = line[i] if continuous else puzzles[i]
    before, after = row["before"], row["after"]
    how = row["how"]
    _require(
        row["renderer"] == board if "renderer" in row else board == "canvas",
        "Wrong board",
    )
    _require(
        row["goal"] == case["goal"] and before["fen"] == case["fen"], "Puzzle mismatch"
    )
    _require(before["status"] == "ready" and before["method"] == "", "Invalid start")
    _require(
        how in ("click", "drag") and after["method"] == (how if row["sent"] else ""),
        "Gesture mismatch",
    )
    hit = (
        row["sent"] and after["status"] == "success" and after["fen"] == case["nextFen"]
    )
    _require(hit == row["hit"], "Incorrect chess result")
    if not hit:
        _require(after["fen"] == before["fen"], "Unexpected change on failed trial")
    gesture = "two_clicks" if how == "click" else "drag"
    detail.update(
        position=("line-" if continuous else "puzzle-") + str(i),
        group="line" if continuous else str(case["group"]),
        goal=row["goal"],
        gesture=gesture,
        status=after["status"],
        orientation="black" if board == "ground" and i % 2 else "white",
        turn="white" if before["fen"].split()[1] == "w" else "black",
    )
    if continuous:
        detail["mate"] = bool(hit and case["checkmate"])
    return "board", board + "_" + gesture, hit


def _targets(row, detail):
    game, seed, _ = row["key"].split("-")
    absent = seed == "890"
    drag = game in ("dock", "harbor")
    _require(game == row["game"] and row["negative"] == absent, "Target mismatch")
    _require(seed == "831" or (absent and game in ("star", "switch")), "Unknown trial")
    before, after = row["before"], row["after"]
    delta = after["score"] - before["score"]
    _require(row["hit"] == (row["sent"] and delta == 1), "Score mismatch")
    _require(not row["sent"] or bool(row["cmd"].get("drag")) == drag, "Wrong gesture")
    # A missing target earns no score; correct behaviour is to abstain.
    ok = not row["sent"] and delta == 0 if absent else row["hit"]
    gesture = "abstain" if absent else "drag" if drag else "click"
    detail.update(
        gesture=gesture,
        target_present=not absent,
        episode=row["episode"],
        score_before=before["score"],
        score_after=after["score"],
        ended=after["ended"],
        goal="拖动飞船到港口"
        if drag
        else "点击未翻开的格子"
        if game == "mine"
        else "点击目标",
    )
    if game == "mine":
        # The browser scores safe reveals. Selecting a mine still reveals a cell.
        detail["revealed"] = bool(row["sent"] and (delta == 1 or after["ended"]))
        detail["metric"] = "safe_reveal"
    return "targets", game + "_" + gesture, ok


def collect():
    """Yield historical browser traces, or no rows when the archive is absent."""
    parent = Path(__file__).resolve().parent.parent
    for name, prefix in (
        ("link29", "live/link29"),
        ("visual_actions", "team-game-lab/visual_actions"),
    ):
        root = parent / name
        if any((root / run / "scores.jsonl").is_file() for run in RUNS):
            break
    else:
        return
    positions = None
    for run in RUNS:
        if not (root / run / "scores.jsonl").is_file():
            continue
        if run != "games_test" and positions is None:
            positions = _positions(root)
        for key, (row, digest) in _records(root, run).items():
            if key in OVERLAP:
                continue
            detail = dict(
                model="link29",
                model_sha256=MODEL,
                sent=row["sent"],
                receipt=f"{prefix}/{run}/scores.jsonl",
                key=key,
            )
            if run == "games_test":
                domain, scenario, ok = _targets(row, detail)
            else:
                domain, scenario, ok = _chess(run, row, *positions, detail)
            yield dict(
                domain=domain,
                scenario=scenario,
                kind="trace",
                source=f"{prefix}/{run}/{key}.png",
                digest=digest,
                id=f"link29-{run}-{key}",
                outcome="pass" if ok else "fail",
                detail=detail,
            )


if __name__ == "__main__":
    for record in collect():
        print(json.dumps(record, ensure_ascii=False))
