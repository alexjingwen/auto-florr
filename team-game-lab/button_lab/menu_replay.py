from head import *
import re, cv2, florr_actor


def frames():
    seen = set()
    for folder in ("actor-progress/florr", "actor-review"):
        for path in sorted((root / "training" / folder).rglob("sample.json")):
            r = json.loads(path.read_text())
            if r.get("game") != "florr":
                continue
            o = r["objective"]
            task = o["task"]
            state = {"recover": "unknown", "enter": "lobby", "ack": "offline"}.get(task)
            if not state:
                continue
            pos = re.search(r"当前指针像素位置\[(\d+), *(\d+)\]", r.get("prompt", ""))
            f = path.with_name("actor.png")
            if not pos or not f.exists():
                continue
            key = hashlib.sha256(f.read_bytes()).digest()
            if key in seen:
                continue
            seen.add(key)
            im = cv2.imread(str(f))
            h, w = im.shape[:2]
            check = florr_actor.named_control(im, task, state, o["text"])
            if not check:
                continue
            n, x, y, a, b = check
            yield (
                Image.open(f),
                (
                    [[n, x * W / w, y * H / h, a * W / w, b * H / h]],
                    [int(pos[1]) * W / w, int(pos[2]) * H / h],
                ),
            )
