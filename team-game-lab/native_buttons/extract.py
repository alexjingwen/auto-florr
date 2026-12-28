from fast import *

rows = json.loads(
    Path("real_train.json" if "--real" in sys.argv else "full.json").read_text()
)
m, p = init()
fn = Prefix(m, p)
for i, r in enumerate(rows):
    if fp(r).exists():
        continue
    if i % 4 == 0:
        guard()
    h, y = fn.run(r)
    if i in (0, 10, 20):
        h0, y0 = features(m, p, r)
        a, b = h.astype(mx.float32), h0.astype(mx.float32)
        cos = (
            ((a * b).sum(-1) / mx.sqrt((a * a).sum(-1) * (b * b).sum(-1))).mean().item()
        )
        print("check", i, cos)
        assert cos > 0.995 and y.tolist() == y0.tolist()
    mx.save_safetensors(str(fp(r)), dict(h=h, y=y))
    if i % 8 == 7:
        print(
            i + 1,
            round(mx.get_peak_memory() / 2**30, 2),
            monitor.gateway_load(),
            time.time(),
        )
