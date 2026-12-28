from pathlib import Path
import json, hashlib, collections
from PIL import Image


def digest(f):
    with Image.open(f) as im:
        return hashlib.sha256(im.convert("RGB").tobytes()).hexdigest()


r = json.loads(Path("extra.json").read_text())
real = json.loads(Path("real.json").read_text())
seen = {digest(f) for f, t in real}
train = []
test = []
r.sort(
    key=lambda i: json.loads(Path(i["frame"]).with_name("sample.json").read_text())[
        "time"
    ]
)
for item in r:
    f = item["frame"]
    key = digest(f)
    if key in seen:
        continue
    seen.add(key)
    sample = json.loads(Path(f).with_name("sample.json").read_text())
    c = sample["receipt"]["cursor"]
    info = dict(item, actual=[c[0] - item["dx"], c[1] - item["dy"]])
    if len(train) < 24:
        keys = ["LB", "LB"] + [""] * 4 if item["click"] else [""] * 6
        raw = (
            "<|action_start|>"
            + "<|action_sep|>".join([f"{item['dx']} {item['dy']} 0", *keys])
            + "<|action_end|>"
        )
        train.append(
            dict(
                id=500 + len(train),
                frame=f,
                game="real",
                kind=item["kind"],
                split="train",
                goal=item["goal"],
                action=raw,
            )
        )
    else:
        test.append(info)
print(
    "train",
    collections.Counter(x["kind"] for x in train),
    "later",
    collections.Counter(x["kind"] for x in test),
)
Path("real_train.json").write_text(json.dumps(train, ensure_ascii=False))
Path("later.json").write_text(json.dumps(test, ensure_ascii=False))
