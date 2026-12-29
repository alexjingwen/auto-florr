"""比较文字模型和独立转录的整词。直接使用当前画面，拒绝不唯一的按钮。"""

import subprocess, struct, select, json, math, sys
from concurrent.futures import ThreadPoolExecutor
import cv2
from env38 import D, SOURCE, guard
from votes38 import position
import multi36, isolate36, word_actor
from paths34 import APP


class OCR:
    def __init__(self):
        self.p = subprocess.Popen(
            [str(D / "ocr38")], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        )

    def __call__(self, im):
        ok, png = cv2.imencode(".png", im)
        if not ok or not 0 < png.size <= 16777216:
            raise ValueError("bad screen")
        self.p.stdin.write(struct.pack(">I", png.size))
        self.p.stdin.write(png.tobytes())
        self.p.stdin.flush()
        if not select.select([self.p.stdout], [], [], 12)[0]:
            raise TimeoutError("Vision OCR")
        items = json.loads(self.p.stdout.readline())
        if not isinstance(items, list):
            raise ValueError("no OCR result")
        return items

    def close(self):
        self.p.stdin.close()
        try:
            self.p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.p.terminate()
            self.p.wait(timeout=3)
        self.p.stdout.close()


def select_word(items, label, shape, fast):
    h, w = shape[:2]
    choices = []
    conflict = False
    for r in items:
        text = "".join(r["text"].split())
        a, b, u, v = r["x"] * w, r["y"] * h, r["w"] * w, r["h"] * h
        if not all(map(math.isfinite, [a, b, u, v])) or u <= 0 or v <= 0:
            continue
        if text == label:
            choices.append(((a + u / 2, b + v / 2), r["conf"]))
        elif (
            fast is not None
            and a <= fast[0] <= a + u
            and b <= fast[1] <= b + v
            and (
                len(text) > len(label) or (len(text) == len(label) and r["conf"] >= 0.9)
            )
        ):
            conflict = True
    if len(choices) > 1:
        return None, "duplicate"
    if fast is not None:
        if conflict:
            return None, "conflict"
        if choices and math.dist(choices[0][0], fast) > max(10, 0.02 * w):
            return None, "disagree"
        return fast, "agreed" if choices else "glyph"
    if choices and choices[0][1] >= 0.9:
        return choices[0][0], "ocr"
    return None, "missing"


class Verified:
    def __init__(self, conditional=False):
        self.conditional = conditional
        self.net = multi36.model(SOURCE / "research36/cursor36.safetensors")
        self.reader = word_actor.load(
            SOURCE / "link32/glyph32.safetensors", expanded=True, wide=True
        )
        self.ocr = OCR()
        self.n = 0

    def __call__(self, im, marked, label, drag=False):
        self.n += 1
        if self.n % 8 == 1:
            guard()
        if drag:
            command, info = isolate36.action(
                self.reader, self.net, im, marked, label, True
            )
            return dict(command or {"act": False}, diagnostics=info)
        if self.conditional:
            command, info = isolate36.action(
                self.reader, self.net, im, marked, label, False
            )
            if command or info["reason"] == "pointer_rejected":
                return dict(command or {"act": False}, diagnostics=info)
        x, y, _ = isolate36.locate(self.net, im, marked)
        if not math.isfinite(x + y):
            return dict(act=False, diagnostics=dict(reason="no_cursor"))
        fast = None
        if label in self.reader.words[:-1]:
            p, u, v = word_actor.locate(self.reader, im, [label])[label]
            if p >= 0.995:
                fast = (u, v)
            else:
                fast = position(self.reader, im, [label])[0]
        target, reason = select_word(self.ocr(im), label, im.shape, fast)
        if target is None:
            return dict(act=False, diagnostics=dict(reason=reason))
        return dict(
            act=True,
            dx=round(target[0] - x),
            dy=round(target[1] - y),
            drag=None,
            diagnostics=dict(reason=reason),
        )


def groups(tag):
    return [[g, 24 if j < 5 else 22, 389201 + j] for j, g in enumerate(multi36.GAMES)]


def run(tag):
    multi36.DEST = D / "multi"
    multi36.groups = groups
    multi36.HERE = SOURCE / "research36"
    if tag == "control":
        multi36.play(["test"])
    elif tag in ("verified", "conditional"):
        driver = multi36.load_arena()
        with ThreadPoolExecutor(max_workers=1) as pool:
            actor = pool.submit(Verified, tag == "conditional").result()
            try:

                def step(*args):
                    return pool.submit(actor, *args).result()

                driver.run(tag, groups(tag), step, (APP / "ego/adaptive.mjs").as_uri())
            finally:
                actor.ocr.close()
    else:
        raise ValueError(tag)


if __name__ == "__main__":
    for tag in sys.argv[1:]:
        run(tag)
