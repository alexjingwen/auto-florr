"""Re-run real observations with logged pointer starts, without dispatching input."""

from env30 import guard, here, root
import cv2, json, collections, tempfile, os
from pathlib import Path
from unittest.mock import patch
from vision import tower
import button_actor, florr_actor, team_vision, florr_status

os.chdir(here)


def check():
    guard(True)
    rows = []
    for f in ("actor-turns.previous", "actor-turns.jsonl"):
        log = root / "logs" / f
        if not log.exists():
            continue
        for line in log.read_text().splitlines():
            r = json.loads(line)
            if r.get("game") != "florr" or not float(
                Path("started").read_text()
            ) <= r.get("time", 0) < float(Path("restart_time").read_text()):
                continue
            if (
                (r.get("states") or {}).get("A") == "lost"
                and r.get("roles", {}).get("A") == "ack"
                and r.get("pointers")
            ):
                rows.append(r)
    if not rows:
        raise RuntimeError("No logged outage")
    image = cv2.imread("laterA.png")
    h, w = image.shape[:2]
    control = florr_actor.named_control(image, "ack", "lost", "确定")
    assert florr_status.classify("laterA.png") == "lost" and control
    counts = collections.Counter()
    positions = set()
    v = tower()
    with tempfile.TemporaryDirectory() as tmp:
        name = Path(tmp) / "marked.png"
        for r in rows:
            guard()
            p = r["pointers"]["A"]
            packet = r["inputs"]["A"]
            if isinstance(packet, dict):
                p = [p[0] - packet["dx"], p[1] - packet["dy"]]
            positions.add(tuple(p))
            im = image.copy()
            florr_actor.draw_cursor(im, p)
            assert cv2.imwrite(str(name), im)
            move, detail = button_actor.propose_menu(v, name, "确定")
            prop = dict(action=move, diagnostics=dict(detail, buttonHead=226))
            with (
                patch("florr_actor.team_runtime.infer", return_value=prop),
                patch("florr_actor.team_vision.predict_button", return_value={}),
            ):
                feedback = {}
                result = florr_actor.menu_step(
                    "A", name, control, p, (w, h), False, feedback
                )
            a = team_vision.packet(result.get("action"))
            ok = a and team_vision.verified_pointer_action(
                control, control, p, a, (w, h)
            )
            counts[feedback.get("reader", "none") if ok else "reject"] += 1
    print(len(rows), len(positions), dict(counts))


if __name__ == "__main__":
    check()
