import os, json, subprocess
from pathlib import Path

T = Path(os.environ["T"])
A = Path(os.environ["PREV"])


def collect(name):
    seen = set()
    rows = []
    for r in map(json.loads, (A / name / "receipts.jsonl").read_text().splitlines()):
        if r["game"] in ["target", "mine", "dock", "lights"] or r["scene"] in seen:
            continue
        if r["step"] != 0 or r["result"] not in ["score", "wait"]:
            continue
        seen.add(r["scene"])
        rows.append(
            dict(
                file=str(A / name / r["frame"]),
                goal=r["prompt"],
                start=r["start"],
                cmd=r["action"]["cmd"],
                wait=r["wait"],
                game=r["game"],
            )
        )
    p = subprocess.run(
        [str(T / "text47"), *[r["file"] for r in rows]],
        text=True,
        capture_output=True,
        check=True,
    )
    with (T / (name + ".jsonl")).open("w") as f:
        for r, b in zip(rows, p.stdout.splitlines(), strict=True):
            print(json.dumps(dict(r, words=json.loads(b)), ensure_ascii=False), file=f)


if __name__ == "__main__":
    for name in ["regular", "short", "confirm"]:
        collect(name)
