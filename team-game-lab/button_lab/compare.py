from clicks import *


def check(count):
    model = Ground()
    model.load_weights(f"head{count}.safetensors")
    if count == 82:
        gate = gate_model()
        gate.load_weights("click.safetensors")
    else:
        gate = train(model, f"click{count}.safetensors")
    for split, parts in [
        ("large", [48, 49]),
        ("small", [80, 81]),
        ("held backgrounds", range(226, 234)),
    ]:
        print(count, split, end=" ")
        report(gate, *dataset(model, parts))
    for split in ("real", "recent"):
        if not Path(split + ".json").exists():
            continue
        z = mx.load(split + ".safetensors")["z"]
        truth = json.loads(Path(split + ".json").read_text())
        stats = evaluate(model, [(z, truth, None, None)], 0)
        known = grade(model, z, truth)
        clicks = np.asarray(mx.sigmoid(gate(features(model, z))).squeeze(-1)) >= 0.85
        print(
            count,
            split,
            len(truth),
            "localized",
            stats["localized"],
            "raw",
            stats["raw_hits"],
            "clicks",
            int((known[:, :, 1] & clicks).sum()),
            "hits",
            int((known[:, :, 0] & clicks).sum()),
        )


if __name__ == "__main__":
    for count in map(int, sys.argv[1:] or [82, 178, 226]):
        check(count)
