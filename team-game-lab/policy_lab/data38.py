"""独立采集与历史参考。推理只接收图片和指令。"""

from pathlib import Path
import hashlib, json, sys
from env38 import D, SOURCE, ARTIFACTS, guard
import lab36


def digest(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def store(path, value):
    if path.exists():
        if json.loads(path.read_text()) != value:
            raise ValueError(f"changed {path.name}")
    else:
        path.write_text(json.dumps(value, ensure_ascii=False))


def root(which):
    assert which in ("dev", "blind", "cross")
    d = D / which
    d.mkdir(exist_ok=True)
    (d / "frames").mkdir(exist_ok=True)
    return d


def materialize(which):
    d = root(which)
    if which == "blind":
        from blind38 import tasks

        lab36.tasks = tasks
        lab36.SWAP = False
        lab36.DATA = d
        lab36.FRAMES = d / "frames"
        lab36.capture()
        blocked = set()
        for path in ("grpo37/run", "research36/run", "research36/run/swap"):
            blocked.update(
                r["digest"]
                for r in json.loads((SOURCE / path / "inputs.json").read_text())
            )
        assert not blocked.intersection(
            {r["digest"] for r in json.loads((d / "inputs.json").read_text())}
        )
    else:
        folder = ARTIFACTS / "round35"
        cases = json.loads((folder / f"{which}.json").read_text())
        stripped = []
        for r in cases:
            if which == "dev":
                goal = r["scenario"]["goal"]
                uid = str(r["scenario"]["seed"])
                r["id"] = uid
                img = folder / (uid + ".png")
            else:
                goal = r["goal"]
                uid = r["id"]
                img = Path(r["frame"])
            assert img.is_file() and digest(img) == r["digest"]
            dest = d / "frames" / (uid + ".png")
            if not dest.exists():
                dest.symlink_to(img.resolve())
            stripped.append(dict(id=uid, goal=goal, digest=r["digest"]))
        store(d / "inputs.json", stripped)
        store(d / "cases.json", cases)
    print(which, len(list(inputs(which))), flush=True)


def inputs(which):
    d = root(which)
    for r in json.loads((d / "inputs.json").read_text()):
        img = d / "frames" / (r["id"] + ".png")
        if digest(img) != r["digest"]:
            raise ValueError("bad frame")
        yield r["id"], img, r["goal"]


def read(path):
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def append(path, row):
    with path.open("a") as f:
        print(json.dumps(row, ensure_ascii=False), file=f)


def pending(which, path):
    done = read(path)
    items = list(inputs(which))
    assert [r["id"] for r in done] == [x[0] for x in items[: len(done)]]
    for i, (uid, img, goal) in enumerate(items):
        if i >= len(done):
            guard()
            if (D / "STOP").exists():
                raise InterruptedError("STOP")
            yield i, uid, img, goal


if __name__ == "__main__":
    for w in sys.argv[1:]:
        if w == "--check":
            from blind38 import check

            check()
        else:
            materialize(w)
