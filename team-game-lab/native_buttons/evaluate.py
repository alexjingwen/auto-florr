from common import *
import florr_actor, team_vision, cv2


def cases():
    cases = []
    for f, truth in json.loads(Path("real.json").read_text()):
        [(n, x, y, w, h)], (px, py) = truth
        with Image.open(f) as im:
            sx, sy = im.width / 448, im.height / 256
        cases.append(
            (
                "original",
                f,
                n,
                [round(px * sx), round(py * sy)],
                (n, round(x * sx), round(y * sy), round(w * sx), round(h * sy)),
            )
        )
    for row in json.loads(Path("later.json").read_text()):
        f = row["frame"]
        info = json.loads(Path(f).with_name("sample.json").read_text())
        obj = info["objective"]
        task = obj["task"]
        ctrl = florr_actor.named_control(
            cv2.imread(f),
            task,
            {"enter": "lobby", "ack": "offline", "recover": "unknown"}[task],
            obj["text"],
        )
        assert ctrl
        cases.append(("later", f, ctrl[0], row["actual"], ctrl))
    for i in [0, 2, 4, 7, 9, 12, 15, 16]:
        _, f, _, p, c = cases[i]
        cases.append(("absent", f, "导出存档", p, c))
    return cases


def grade(a, p, c, absent, size):
    act = team_vision.packet(a)
    if not act:
        return "invalid"
    keys = [key for part in act["keys"] for key in part]
    if act.get("wheel") or any(k != "LB" for k in keys):
        return "other"
    if not (keys or act["dx"] or act["dy"]):
        return "idle"
    if absent:
        return "miss" if keys else "move"
    valid = team_vision.verified_pointer_action(c, c, p, act, size)
    if keys:
        return "hit" if valid else "miss"
    if not valid or not florr_actor.approaches_button(c, p, act):
        return "rejected"
    _, x, y, w, h = c
    return (
        "enter"
        if x <= p[0] + act["dx"] < x + w and y <= p[1] + act["dy"] < y + h
        else "closer"
    )


items = cases()
print("cases", Counter(r[0] for r in items))
m, p = init()
head = m.language_model.lm_head
variants = {
    "base": None,
    **{tag: mx.load(tag + "-best.safetensors") for tag in ("button", "mixed")},
}
out = Path("eval.jsonl")
seen = (
    {(r["id"], r["tag"]) for r in map(json.loads, out.open())}
    if out.exists()
    else set()
)
for i, (group, f, n, pos, ctrl) in enumerate(items):
    order = list(variants)
    random.Random(29 + i).shuffle(order)
    for tag in order:
        if (i, tag) in seen:
            continue
        guard()
        m.language_model.lm_head = FastHead(head, variants[tag])
        pred = infer(m, p, f, f"点击「{n}」按钮。")
        with Image.open(f) as im:
            result = grade(pred["action"], pos, ctrl, group == "absent", im.size)
        with out.open("a") as log:
            print(
                json.dumps(
                    dict(id=i, tag=tag, group=group, result=result, sec=pred["sec"])
                ),
                file=log,
            )
    print(i, group, round(mx.get_peak_memory() / 2**30, 2))
