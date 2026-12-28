from expand import *
import cv2, florr_actor


def source():
    backgrounds = {}
    samples = {}
    for path in sorted((root / "training").glob("actor-*/**/sample.json")):
        r = json.loads(path.read_text())
        game = r.get("game")
        if game not in ("florr", "minecraft"):
            continue
        task = r["objective"]["task"]
        if task == "play":
            f = path.with_name("after.png")
            if f.exists():
                backgrounds[hashlib.sha256(f.read_bytes()).hexdigest()] = (game, f)
            continue
        if (
            game != "florr"
            or r.get("evidence", {}).get("feedback", {}).get("view") != "model_pointer"
            or "当前指针" in r.get("prompt", "")
        ):
            continue
        rec = r.get("receipt")
        if not isinstance(rec, dict) or not rec.get("cursor"):
            continue
        f = path.with_name("actor.png")
        if not f.exists():
            continue
        im = cv2.imread(str(f))
        h, w = im.shape[:2]
        state = {"recover": "unknown", "enter": "lobby", "ack": "offline"}.get(task)
        box = florr_actor.named_control(im, task, state, r["objective"]["text"])
        if not box:
            continue
        n, x, y, a, b = box
        u, v = rec["cursor"]
        samples[hashlib.sha256(f.read_bytes()).hexdigest()] = (
            f,
            [
                [[n, x * W / w, y * H / h, a * W / w, b * H / h]],
                [(u - rec["dx"]) * W / w, (v - rec["dy"]) * H / h],
            ],
        )
    return backgrounds, samples


if __name__ == "__main__":
    bg, samples = source()
    print(
        "backgrounds",
        Counter(g for g, f in bg.values()),
        "test",
        Counter(t[0][0][0] for _, t in samples.values()),
    )
    if "--count" in sys.argv:
        sys.exit()
    v = tower()
    # Partition by the original image hash before any rendering.
    manifest = Path("backgrounds.json")
    if manifest.exists():
        ids = json.loads(manifest.read_text())
    else:
        ids = sorted(bg)
        manifest.write_text(json.dumps(ids))
    if len(ids) < 48:
        raise RuntimeError("Need at least 48 distinct play frames")
    pool = [bg[k][1] for k in ids[24:]]
    held = [bg[k][1] for k in ids[:24]]
    print("held backgrounds", Counter(bg[k][0] for k in ids[:24]))

    def render(seed):
        with Image.open(random.Random(seed + 1).choice(pool)) as im:
            return small(seed, im)

    extract(v, 178, 226, render)
    pool = held
    extract(v, 226, 234, render)
    if samples:
        truth = []
        zs = []
        for f, t in samples.values():
            guard()
            with Image.open(f) as im:
                zs.append(encode(v, im))
            truth.append(t)
        mx.save_safetensors("recent.safetensors", dict(z=mx.stack(zs)))
        Path("recent.json").write_text(json.dumps(truth))
