"""Optional retrieval prior for the local MLX actor. No game IDs or page state."""
import json
import hashlib
from itertools import islice
from pathlib import Path
import re

import cv2
import numpy as np

ALLOWED = {"LB", "Space", "Left", "Right", "Up", "Down", "W", "A", "S", "D"}
SEP = "<|action_sep|>"


def thumbnail(frame):
    return cv2.resize(frame, (80, 48), interpolation=cv2.INTER_AREA).astype("float32")


def patch(frame, point):
    x, y = point
    if not (28 <= x <= frame.shape[1] - 28 and 28 <= y <= frame.shape[0] - 28):
        return None
    roi = frame[y - 28 : y + 28, x - 28 : x + 28]
    if roi.std(axis=(0, 1)).max() < 10:
        if not (50 <= x <= frame.shape[1] - 50 and 50 <= y <= frame.shape[0] - 50):
            return None
        roi = frame[y - 50 : y + 50, x - 50 : x + 50]
        if roi.std(axis=(0, 1)).max() < 10:
            return None
    return roi.copy()


def locate(frame, ref):
    if ref is None:
        return None
    score = cv2.matchTemplate(frame, ref, cv2.TM_SQDIFF_NORMED)
    minimum, _, (x, y), _ = cv2.minMaxLoc(score)
    if minimum > 0.045:
        return None
    return (x + ref.shape[1] // 2, y + ref.shape[0] // 2)


def moving_marker(first, second):
    """Look for a compact, single-color object translating between demonstrations."""
    if first.shape != second.shape:
        return None
    changed = cv2.cvtColor(cv2.absdiff(first, second), cv2.COLOR_BGR2GRAY) > 24
    pixels = first[changed]
    if not 20 < len(pixels) < first.shape[0] * first.shape[1] // 10:
        return None
    colors, counts = np.unique(pixels, axis=0, return_counts=True)
    for i in np.argsort(-counts)[:3]:
        if counts[i] < 12:
            break
        color = tuple(map(int, colors[i]))
        a, b = [cv2.inRange(frame, color, color) for frame in (first, second)]
        area = cv2.countNonZero(a)
        if area > counts[i] * 1.5 or abs(area - cv2.countNonZero(b)) > area * 0.15:
            continue
        x, y, w, h = cv2.boundingRect(a)
        u, v, r, s = cv2.boundingRect(b)
        if (
            min(w, h) >= 5
            and max(w, h) < min(a.shape) // 4
            and abs(w - r) + abs(h - s) <= 3
            and abs(x - u) + abs(y - v) > min(w, h) // 2
        ):
            return color
    return None


def neighborhood(image, color):
    mask = cv2.inRange(image, color, color)
    x, y, w, h = cv2.boundingRect(mask)
    if min(w, h) < 5 or max(w, h) >= min(mask.shape) // 4:
        return None
    size = max(w, h)
    center = (x + w // 2, y + h // 2)
    return [
        cv2.resize(
            cv2.getRectSubPix(image, (n * size, n * size), center),
            (24, 24),
            interpolation=cv2.INTER_AREA,
        ).astype("float32")
        for n in (1, 3, 5)
    ]


class Memory:
    def __init__(self, root):
        self.entries = []
        self.keyboard = {}
        self.markers = {}
        self.previous = None
        root = Path(root).resolve()
        with (root / "train.jsonl").open(encoding="utf-8") as data:
            for line in islice(data, 1500):
                try:
                    self._add(root, line)
                except (
                    KeyError,
                    IndexError,
                    TypeError,
                    AttributeError,
                    ValueError,
                    OSError,
                    cv2.error,
                ):
                    # A malformed demonstration must not stop a worker.
                    continue
        if self.entries:
            self.features = np.stack([e[0] for e in self.entries])

        self.previous = None
        self.colors = {
            i: self.markers[episode]
            for i, (episode, _) in self.keyboard.items()
            if episode in self.markers
            and list(self.markers.values()).count(self.markers[episode]) >= 2
        }
        self.local = {
            i: neighborhood(frame, self.markers[episode])
            for i, (episode, frame) in self.keyboard.items()
            if i in self.colors
        }
        self.keyboard.clear()

    def _add(self, root, line):
        r = json.loads(line)
        name = (root / r["images"][0]).resolve()
        if not name.is_relative_to(root):
            return
        raw = r["messages"][-1]["content"]
        if not raw.startswith("<|action_start|>") or not raw.endswith("<|action_end|>"):
            return
        head, *keys = (
            raw.removeprefix("<|action_start|>")
            .removesuffix("<|action_end|>")
            .split(SEP)
        )
        if len(keys) != 6 or not set(" ".join(keys).split()) <= ALLOWED:
            return
        dx, dy, wheel = map(int, head.split())
        if wheel or not any(keys):
            return
        image = cv2.imread(str(name))
        if image is None:
            return
        start = end = None
        if "LB" in "".join(keys):
            goal = r["messages"][0]["content"].split("**当前目标**")[-1]
            pos = re.search(r"\[(\d+),\s*(\d+)\]", goal)
            if not pos:
                return
            x, y = map(int, pos.groups())
            end = patch(image, (x + dx, y + dy))
            if end is None:
                return
            if all(key.strip() == "LB" for key in keys):
                start = patch(image, (x, y))
                if start is None:
                    return
        elif dx or dy:
            return
        if end is None and "episode" in r and isinstance(r.get("step"), int):
            episode = r["episode"]
            small = image[::3, ::3].copy()
            if (
                episode not in self.markers
                and self.previous is not None
                and self.previous[:2] == (episode, r["step"] - 1)
            ):
                color = moving_marker(self.previous[2], small)
                if color:
                    self.markers[episode] = color
            self.previous = (episode, r["step"], small)
            self.keyboard[len(self.entries)] = (episode, small)
        self.entries.append((thumbnail(image), image.shape[:2], keys, start, end))

    def retrieve(self, image, cursor, *, retry=False, diagnostics=None):
        if not self.entries:
            return []
        dist = np.abs(self.features - thumbnail(image)).mean(axis=(1, 2, 3))
        # A moved focus indicator can change very few global pixels. Compare
        # neighborhoods only when multiple episodes share one learned marker.
        nearest = np.argsort(dist)
        if dist.min() <= 4 and self.local.get(nearest[0]) is not None:
            color = self.colors[nearest[0]]
            view = neighborhood(image[::3, ::3].copy(), color)
            if view:
                ranks = []
                for i, ref in self.local.items():
                    if (
                        not ref
                        or self.colors[i] != color
                        or dist[i] > dist.min() + 3
                        or image.shape[:2] != self.entries[i][1]
                    ):
                        continue
                    delta = [np.abs(a - b).mean() for a, b in zip(ref, view)]
                    if delta[0] < 12:
                        ranks.append((delta[0] + delta[1] + delta[2] * 0.3, i))
                if ranks:
                    ranks.sort()
                    if diagnostics is not None:
                        diagnostics["localized"] = True
                    return list(
                        dict.fromkeys(
                            "<|action_start|>0 0 0"
                            + SEP
                            + SEP.join(self.entries[i][2])
                            + "<|action_end|>"
                            for d, i in ranks
                            if d <= ranks[0][0] + 1.5
                        )
                    )[:3]
        choices = []
        for idx in nearest[:10]:
            if dist[idx] > min(4.0 if retry else 3.5, dist.min() + 0.55):
                break
            _, shape, keys, start, end = self.entries[idx]
            if image.shape[:2] != shape:
                continue
            dx = dy = 0
            if end is not None:
                target = locate(image, end)
                if target is None:
                    continue
                if start is not None:
                    source = locate(image, start)
                    if source is None:
                        continue
                    if np.linalg.norm(np.subtract(cursor, source)) > 8:
                        target = source
                        keys = [""] * 6
                dx, dy = target[0] - cursor[0], target[1] - cursor[1]
            raw = (
                "<|action_start|>"
                + SEP.join([f"{dx} {dy} 0", *keys])
                + "<|action_end|>"
            )
            if raw not in choices:
                choices.append(raw)
            if len(choices) >= 3:
                break
        return choices


class Prior:
    """Soft action selection, then complete a selected non-idle path atomically.

    Before leaving the idle prefix, all tokens remain available. Once the
    model selects a matching movement/key, avoid splicing in arbitrary
    digits or dropping the click from the tail of a multi-token action.
    """

    def __init__(self, tokenizer, examples, strength, *, ranked=True):
        self.paths = [tokenizer.encode(x, add_special_tokens=False) for x in examples]
        idle = "<|action_start|>0 0 0" + SEP * 6 + "<|action_end|>"
        self.idle = tokenizer.encode(idle, add_special_tokens=False)
        self.ranked = ranked
        self.strength = strength
        self.prefix = []
        self.initial = True
        self.trace = []

    def __call__(self, tokens, logits):
        import mlx.core as mx

        if not self.strength or not self.paths:
            return logits
        if not self.initial:
            self.prefix.append(int(tokens[-1].item()))
        self.initial = False
        i = len(self.prefix)
        weights = {}
        for rank, path in enumerate(self.paths):
            if len(path) > i and path[:i] == self.prefix:
                weights.setdefault(path[i], max(0.0, self.strength - (rank * 0.5 if self.ranked else 0)))
        if not weights:
            return logits
        best = int(mx.argmax(logits[0]).item())
        self.trace.append(
            round(float((logits[0, best] - mx.max(logits[0, list(weights)])).item()), 2)
        )
        committed = self.prefix != self.idle[:i]
        bonus = (
            mx.full_like(logits, -float("inf")) if committed else mx.zeros_like(logits)
        )
        for tok, value in weights.items():
            bonus[0, tok] = value
        return logits + bonus


class Feedback:
    """Only retry unchanged views within a single, owned actor process."""

    def __init__(self):
        self.last = None
        self.failed = set()
        self.idle = False

    def prepare(self, image, cursor):
        key = (
            image.shape,
            hashlib.blake2b(image, digest_size=16).digest(),
            tuple(cursor),
        )
        if key != self.last:
            self.failed.clear()
            self.idle = False
        self.last = key
        return self.idle or bool(self.failed)

    def observe(self, action, raw):
        self.idle = False
        if not action:
            return
        mouse = action.get("mouse") or {}
        if not (mouse.get("dx") or mouse.get("dy") or mouse.get("wheel") or any(action.get("keys_33ms", []))):
            self.idle = True
        else:
            self.failed.add(raw.strip())


def steering_paths(request):
    # Coordinates are candidate offsets in the actor image. The model selects
    # the native trajectory and duration of the requested interaction.
    if request.get('vocabulary')=='locomotion':
        # Never rank directions. Drop observed collisions and unsupported edges.
        keys=['','W','A','S','D','W A','W D','S A','S D','Space']
        clearance=request.get('clearance') or {}
        if clearance:
            blocked={'头部受阻','台阶或障碍','无安全地面'}
            keys=[key for key in keys if all(clearance.get(k) not in blocked for k in key.split())]
            keys=[key+' Space' if any(clearance.get(k)=='可登台阶' for k in key.split()) else key for key in keys]
        if request.get('recheck') and len(keys)>2:
            keys=keys[1:]
            # A stationary jump doesn't change exposure on land. Keep jumping
            # while moving, and preserve the original vocabulary in water.
            if request.get('hurtRetry') and request.get('dry') and clearance:
                keys=[key for key in keys if key!='Space']
        return ['<|action_start|>'+SEP.join(['0 0 0',*([key]*6)])+'<|action_end|>' for key in keys]
    moves=request['moves']
    if not isinstance(moves,list) or not 1<=len(moves)<=32:
        raise ValueError('invalid movement candidates')
    paths=[]
    for dx,dy in moves:
        if any(type(n)!=int or abs(n)>1024 for n in (dx,dy)):
            raise ValueError('invalid offset')
        choices=request.get('buttons',[request.get('held')])
        if (not isinstance(choices,list) or not 1<=len(choices)<=4 or
                any(k not in (None,'Space','Shift','LB','RB') for k in choices)):
            raise ValueError('invalid held key')
        for key in dict.fromkeys(choices):
            for duration in ([6,3] if key else [0]):
                keys=[key]*duration+['']*(6-duration)
                paths.append('<|action_start|>'+SEP.join([f'{dx} {dy} 0',*keys])+'<|action_end|>')
    return paths


def install(server, root):
    from PIL import Image
    from mlx_vlm import generate
    import mlx.core as mx
    from compact_act_server import check_memory

    base = server.infer
    bank = Memory(root) if root else None
    feedback = Feedback()

    def infer(frames, instruction, history, max_tokens, mode, temperature):
        check_memory()
        if mode == 'LumineDirect':
            from lumine_direct import infer
            return infer(server.MODEL.vision_tower, base, frames, instruction,
                         max_tokens, temperature)
        if mode=='Button226':
            from button_actor import propose_menu
            # Two simultaneous views of the same capture, not a turn history.
            views={'raw_frame':frames[0]} if len(frames)==2 and not history else {}
            action,details=propose_menu(server.MODEL.vision_tower,frames[-1],instruction,**views)
            return dict(action=action,diagnostics=dict(details,buttonHead=226))
        steering=mode=="Steering"
        if not steering and (mode != "VisualMemory" or not bank):
            feedback.last = None
            return base(frames, instruction, history, max_tokens, mode, temperature)
        req = json.loads(instruction)
        frame = cv2.imread(frames[-1])
        if steering:
            retry=bool(req.get('retry'))
            candidates=steering_paths(req)
            match={}
            strength=22.0 if retry else 15.0
            # After a confirmed idle, give all movement directions the same
            # retry margin. The model can still decline the entire vocabulary.
            if retry and req.get('vocabulary')=='locomotion' and req.get('recheck'):
                strength=38.0 if req.get("hurtRetry") else 30.0
        else:
            cursor = req["cursor"]
            retry = feedback.prepare(frame, cursor)
            match = {}
            candidates = [
                raw
                for raw in bank.retrieve(frame, cursor, retry=retry, diagnostics=match)
                if raw not in feedback.failed
            ]
            strength = min(12.0, max(0.0, req.get("strength", 12.0)))
            if retry and strength:
                # A strongly disfavored key can trail idle by over 24 logits.
                # Only extend the retry margin for unambiguous local matches.
                strength += 16.0 if match and len(candidates) == 1 else 4.0
        prompt = server.default_prompt(req["goal"], "Instant")
        text = (
            "<|im_start|>system\n" + prompt + "<|im_end|>\n<|im_start|>user\n"
            "<|vision_start|><|image_pad|><|vision_end|><|im_end|>\n<|im_start|>assistant\n"
        )
        image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        image.thumbnail((704, 448))
        prior = Prior(
            server.PROCESSOR.tokenizer,
            candidates,
            strength,
            ranked=not (steering and req.get("uniform")),
        )
        out = generate(
            server.MODEL,
            server.PROCESSOR,
            text,
            [image],
            max_tokens=48,
            temperature=0.0,
            logits_processors=[prior],
            verbose=False,
        )
        try:
            action = server.parse_action(out.text)
        except ValueError:
            action = None
        if not steering:
            feedback.observe(action, out.text)
        return dict(
            action=action,
            raw=out.text,
            parseError=None if action else "invalid",
            diagnostics=dict(
                selected=out.text in candidates,
                localized=bool(match),
                count=len(candidates),
                retry=retry,
                strength=strength,
                gap=prior.trace,
                peak=round(mx.get_peak_memory() / 2**30, 2),
            ),
        )

    server.infer = infer
