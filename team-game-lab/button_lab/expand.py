from small import small
from vision import *


def extract(encoder, first, end, render):
    for i in range(first, end):
        file = Path("batch%02d.safetensors" % i)
        meta = file.with_suffix(".json")
        if file.exists() and meta.exists():
            continue
        zs = []
        truth = []
        for j in range(32):
            if j % 8 == 0:
                guard()
            im, boxes, p = render(200000 + i * 32 + j)
            zs.append(encode(encoder, im))
            truth.append([boxes, p])
        mx.save_safetensors(str(file), dict(z=mx.stack(zs).astype(mx.float16)))
        meta.write_text(json.dumps(truth, ensure_ascii=False))
        print(
            i,
            round(mx.get_peak_memory() / 2**30, 3),
            monitor.gateway_load(),
            round(shutil.disk_usage(".").free / 2**30, 1),
        )


if __name__ == "__main__":
    extract(tower(), 82, 178, small)
