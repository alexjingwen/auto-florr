"""Fresh full frames. Only the simulator can see collision boxes and cursor state."""

from clicks import *
from small import small


def simulate(make, encoder, model, gate):
    metrics = Counter()
    for i in range(64):
        if not i % 8:
            guard()
        image, buttons, (x, y) = make(93000 + i)
        z = encode(encoder, image)[None]
        for label in names + ["unknown"]:
            result = action(model, gate, z, label)
            exists = any(n == label for n, *_ in buttons)
            key = "present" if exists else "absent"
            metrics[key] += 1
            if result is None:
                continue
            assert result["keys"][0] == ["LB"]
            u, v = x + result["dx"], y + result["dy"]
            selected = next(
                (n for n, a, b, w, h in buttons if a <= u < a + w and b <= v < b + h),
                None,
            )
            if not exists:
                metrics["false"] += 1
            elif selected == label:
                metrics["hits"] += 1
            elif selected:
                metrics["wrong"] += 1
            else:
                metrics["blank"] += 1
    print(make.__name__, metrics, round(mx.get_peak_memory() / 2**30, 3))


if __name__ == "__main__":
    encoder = tower()
    model = Ground()
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 82
    model.load_weights(f"head{count}.safetensors")
    gate = gate_model()
    gate.load_weights(
        "click.safetensors" if count == 82 else f"click{count}.safetensors"
    )
    for make in (scene, small):
        simulate(make, encoder, model, gate)
