"""Ask owned workers to infer from a recorded screen. No dispatch or game commands."""

from pathlib import Path
import cv2, tempfile, sys, json, urllib.request
from env30 import guard
import florr_actor, team_runtime, team_vision, florr_status


def workers():
    url = "http://127.0.0.1:8791/api/state"
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
        url, timeout=10
    ) as r:
        return json.load(r)["background"]["florr"]["workers"]


def probe(file):
    guard()
    state = florr_status.classify(str(file))
    im = cv2.imread(str(file))
    ctrl = florr_actor.named_control(im, "ack", state, "确定")
    if not ctrl:
        raise ValueError("ineligible replay")
    _, x, y, b, h = ctrl
    group = workers()
    if not group:
        raise ValueError("No live workers")
    with tempfile.TemporaryDirectory() as d:
        raw = Path(d) / "check.png"
        pointer = raw.with_suffix(".pointer.png")
        assert cv2.imwrite(str(raw), im)
        token = team_runtime._active.set(group)
        try:
            for slot in group:
                # Replay a visible pointer over the letters in the recorded dialog.
                # This is a stress test. The request sends only image files and text.
                start = (x + b // 2 - 6, y + h // 2 - 6)
                marked = im.copy()
                florr_actor.draw_cursor(marked, start)
                assert cv2.imwrite(str(pointer), marked)
                r = team_runtime.infer(
                    slot, pointer, "确定", button=True, raw_frame=raw
                )
                diag = r.get("diagnostics", {})
                if diag.get("reader") == "glyph31":
                    alt = r
                else:
                    alt = diag.get("alternate", {})
                details = alt.get("diagnostics", {})
                a = team_vision.packet(alt.get("action"))
                ok = bool(
                    a
                    and team_vision.verified_pointer_action(
                        ctrl, ctrl, start, a, (im.shape[1], im.shape[0])
                    )
                )
                print(
                    slot,
                    diag.get("reader"),
                    details.get("reader"),
                    details.get("splitFrame"),
                    details.get("probability"),
                    ok,
                )
                if not (
                    ok
                    and details.get("reader") == "glyph31"
                    and details.get("splitFrame")
                ):
                    raise RuntimeError("new reader failed replay")
        finally:
            team_runtime._active.reset(token)


if __name__ == "__main__":
    probe(Path(sys.argv[1]))
