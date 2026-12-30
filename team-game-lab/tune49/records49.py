"""Private training/validation manifest. Training labels are not runtime inputs."""

import os
import json
import hashlib
from pathlib import Path
from collections import Counter
import florr_growth as growth

T = Path(os.environ["T"])
root = Path(os.environ["LUMINE_RUNS"])


def read(p):
    return [json.loads(v) for v in Path(p).read_text().splitlines()]


def records():
    for folder in ("train", "games_test", "chess_full", "chess_test"):
        d = root / "link29" / folder
        for r in read(d / "scores.jsonl"):
            if not r["hit"] or not r["cmd"].get("drag"):
                continue
            if r["game"] == "chess":
                if r.get("how") != "drag":
                    continue
                src, dst = r["goal"].split("吃")
            else:
                src, dst = "飞船", "港口"
            cmd = r["cmd"]
            xy = [r["x"] + cmd["dx"], r["y"] + cmd["dy"]]
            end = [q + v for q, v in zip(xy, cmd["drag"])]
            split = "test" if "test" in folder else "fit"
            if folder == "chess_full" and r["i"] >= 380:
                continue
            yield dict(
                path=str(d / (r["key"] + ".png")),
                split=split,
                game=r["game"],
                labels=[(src, *xy, 25), (dst, *end, 25)],
                examples=[(src, dst)],
                kind="receipt",
            )
    seen = set()
    for folder in ["florr-upgrade", "florr-tier"]:
        for p in sorted((root / folder / "fixtures").glob("*.png")):
            if folder == "florr-tier" and "inventory" not in p.name:
                continue
            o = growth.read(p)
            if o.get("panel") != "inventory" or not o.get("bagCards"):
                continue
            key = (tuple(o["main"]), tuple(sorted(c["id"] for c in o["bagCards"])))
            if key in seen:
                continue
            seen.add(key)
            import cv2

            im = cv2.imread(str(p))
            cards = [
                (growth.label(c), x + w / 2, y + h / 2, min(w, h) / 2)
                for c in o["bagCards"]
                for x, y, w, h in [c["box"]]
            ]
            slots = [
                (f"主栏第{i + 1}格", *growth.center(im, i, False), 26)
                for i in range(len(o["main"]))
            ]
            examples = [
                (a[0], b[0])
                for a in cards
                for b in slots
                if a[0] != o["main"][int(b[0][3]) - 1]
            ]
            split = (
                "fit"
                if folder == "florr-upgrade" or p.name == "A-inventory-070453.png"
                else "test"
            )
            yield dict(
                path=str(p),
                split=split,
                game="inventory",
                labels=cards + slots,
                examples=examples,
                kind="annotation",
            )

    for folder in (
        "florr-fix/fixtures",
        "florr-tier/fixtures",
        "tune47/connection",
        "tune47/florr",
    ):
        for p in sorted((root / folder).glob("*.png")):
            if folder.startswith("florr-tier") and "-hud-" not in p.name:
                continue
            o = growth.read(p)
            if "main" not in o or o.get("panel") or not o.get("talentButton"):
                continue
            import cv2

            mask = cv2.inRange(cv2.imread(str(p)), (185,) * 3, (255,) * 3)
            labels = []
            for field, name, templates in [
                ("talentButton", "天赋", ["spiral", "spiral2"]),
                ("bagButton", "背包", ["bag"]),
                ("craftButton", "合成", ["craft"]),
            ]:
                if not o.get(field):
                    continue
                choices = []
                for tmpl in templates:
                    ref = growth.masks()[tmpl]
                    _, score, _, (x, y) = cv2.minMaxLoc(
                        cv2.matchTemplate(mask, ref, cv2.TM_CCORR_NORMED)
                    )
                    h, w = ref.shape
                    choices.append((score, x + w / 2, y + h / 2, min(w, h) / 2))
                _, x, y, d = max(choices)
                labels.append((name, x, y, d))
            yield dict(
                path=str(p),
                split="fit" if folder.startswith("florr-fix") else "test",
                game="hud",
                labels=labels,
                examples=[(q[0], q[0]) for q in labels],
                kind="partial",
            )


def main():
    seen = set()
    rows = []
    for r in records():
        sha = hashlib.sha256(Path(r["path"]).read_bytes()).hexdigest()
        if sha in seen:
            continue
        seen.add(sha)
        rows.append(dict(r, sha=sha))
    (T / "manifest.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    )
    print(Counter((r["game"], r["split"]) for r in rows))
    for r in rows:
        if r["game"] == "inventory":
            print(Path(r["path"]).name, r["split"], len(r["labels"]))


if __name__ == "__main__":
    main()
