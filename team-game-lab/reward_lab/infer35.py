"""只给模型原始画面与文字任务，独立记录每个模型的动作。"""

import argparse, json, os, hashlib, time
from pathlib import Path
from paths34 import HERE, guard
from predict34 import Decoder, mx
from sweep35 import plans, OUT

ROUND = HERE / "round35"
GRID = ["base", "balanced", *dict(plans())]


def inputs(split):
    if split == "cross":
        for r in json.loads((ROUND / "cross.json").read_text()):
            yield r["id"], Path(r["frame"]), r["goal"]
    elif split == "extra":
        from predict34 import dev_cases

        old = set(r["id"] for r in dev_cases())
        for r in json.loads((HERE / "manifest.json").read_text()):
            if r["split"] == "valid" and r["id"] not in old:
                yield r["id"], Path(r["frame"]), r["goal"]
    else:
        for r in json.loads((ROUND / (split + ".json")).read_text()):
            s = r["scenario"]
            f = ROUND / (str(s["seed"]) + ".png")
            if hashlib.sha256(f.read_bytes()).hexdigest() != r["digest"]:
                raise ValueError("image changed")
            yield r["id"], f, s["goal"]


def run(name, split, tags):
    if (
        not name.isidentifier()
        or not all(t.isidentifier() for t in tags)
        or len(tags) != len(set(tags))
    ):
        raise ValueError("tags")
    os.umask(0o077)
    data = list(inputs(split))
    dest = HERE / (name + ".jsonl")
    manifest = {
        t: hashlib.sha256((HERE / (t + ".safetensors")).read_bytes()).hexdigest()
        for t in tags
        if t != "base"
    }
    for t in tags:
        if (
            t.startswith("r35")
            and manifest[t] != json.loads((OUT / (t + ".json")).read_text())["sha"]
        ):
            raise ValueError("checkpoint")
    spec = ROUND / (name + ".lock.json")
    config = dict(
        weights=manifest,
        models=tags,
        inputs=[
            [i, hashlib.sha256(f.read_bytes()).hexdigest(), goal] for i, f, goal in data
        ],
    )
    if spec.exists() and json.loads(spec.read_text()) != config:
        raise ValueError("changed run")
    spec.write_text(json.dumps(config, ensure_ascii=False))
    seen = set()
    if dest.exists():
        for l in dest.read_text().splitlines():
            row = json.loads(l)
            key = row["id"], row["tag"]
            if key in seen:
                raise ValueError("duplicate output")
            seen.add(key)
    decoder = Decoder(tags)
    for i, (uid, f, goal) in enumerate(data):
        if all((uid, t) in seen for t in tags):
            continue
        guard()
        start = time.monotonic()
        result = decoder.run(f, goal)
        assert set(result) == set(tags)
        with dest.open("a") as log:
            for tag in tags:
                if (uid, tag) not in seen:
                    print(
                        json.dumps(
                            dict(id=uid, tag=tag, raw=result[tag]), ensure_ascii=False
                        ),
                        file=log,
                    )
        if i % 5 == 0 or i + 1 == len(data):
            print(
                "decoded",
                i + 1,
                len(data),
                round(time.monotonic() - start, 2),
                round(mx.get_peak_memory() / 2**30, 3),
                flush=True,
            )


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("name")
    cli.add_argument("split", choices=["dev", "test", "cross", "extra"])
    cli.add_argument("--tags", nargs="+", default=GRID)
    run(**vars(cli.parse_args()))
