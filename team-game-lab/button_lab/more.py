from small import *

v = tower()
for part in range(50, 82):
    out = Path("batch%02d.safetensors" % part)
    if out.exists() and out.with_suffix(".json").exists():
        continue
    zs = []
    truth = []
    for i in range(32):
        if i % 8 == 0:
            guard()
        im, boxes, p = small(29001 + 32 * part + i)
        zs.append(encode(v, im))
        truth.append([boxes, p])
        if not i and not part:
            print("ready", zs[0].shape)
    mx.save_safetensors(str(out), dict(z=mx.stack(zs).astype(mx.float16)))
    out.with_suffix(".json").write_text(json.dumps(truth, ensure_ascii=False))
    print(
        part + 1,
        round(mx.get_peak_memory() / 2**30, 3),
        monitor.gateway_load(),
        round(shutil.disk_usage(".").free / 2**30, 1),
    )
