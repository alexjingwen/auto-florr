"""Full-frame relative button proposals on the worker's existing vision tower."""

from pathlib import Path
from functools import lru_cache
import mlx.core as mx, mlx.nn as nn
import numpy as np
import cv2
from PIL import Image

W, H = 448, 256
names = "开始 继续 确定 返回 取消 重试 设置 关闭 进入 恢复 Play Back OK Retry".split()


def encode(model, im):
    x = np.asarray(im.convert("RGB").resize((W, H)), dtype=np.float32) / 127.5 - 1
    x = x.reshape(H // 32, 2, 16, W // 32, 2, 16, 3).transpose(0, 3, 1, 4, 6, 2, 5)
    x = np.repeat(x.reshape(-1, 3, 1, 16, 16), 2, axis=2).reshape(-1, 1536)
    z, _ = model(mx.array(x).astype(mx.bfloat16), mx.array([[1, H // 16, W // 16]]))
    mx.eval(z)
    return z.reshape(H // 32, W // 32, 4096)


class Ground(nn.Module):
    def __init__(self):
        super().__init__()
        self.inp = nn.Linear(4096, 128)
        self.ctx = nn.Conv2d(128, 128, 3, padding=1)
        self.norm = nn.LayerNorm(128)
        self.out = nn.Linear(128, len(names) + 5)

    def __call__(self, z):
        a = nn.gelu(self.inp(mx.fast.rms_norm(z, None, 1e-5)))
        o = self.out(nn.gelu(self.norm(self.ctx(a) + a)))
        return o[..., : len(names) + 1], mx.tanh(o[..., len(names) + 1 :]) * 0.75


def decode(model, z):
    s, d = model(z)
    prob = np.asarray(mx.sigmoid(s).astype(mx.float32))
    off = np.asarray(d.astype(mx.float32))
    for a, b in zip(prob, off):
        points = []
        for c in range(len(names) + 1):
            row, col = np.unravel_index(a[:, :, c].argmax(), (8, 14))
            ix = 0 if c < len(names) else 2
            ux, uy = b[row, col, ix : ix + 2]
            points.append(
                (
                    float((col + 0.5 + ux) * 32),
                    float((row + 0.5 + uy) * 32),
                    float(a[row, col, c]),
                )
            )
        yield points


def features(model, z):
    scores, _ = model(z)
    p = np.asarray(mx.sigmoid(scores).astype(mx.float32))
    flat = p.reshape(len(p), -1, len(names) + 1)
    best = np.sort(flat, axis=1)[:, -2:]
    rival = np.zeros_like(best[:, 1, :-1])
    for j in range(len(names)):
        cells = flat[:, :, j].argmax(axis=1)
        rival[:, j] = np.delete(flat[np.arange(len(p)), cells, :-1], j, axis=1).max(
            axis=1
        )
    cursor = np.broadcast_to(best[:, :, -1, None], (len(p), 2, len(names)))
    return mx.array(
        np.stack(
            [*best.transpose(1, 0, 2)[:, :, :-1], *cursor.transpose(1, 0, 2), rival],
            axis=-1,
        )
    )


class Cursor(nn.Module):
    def __init__(self):
        super().__init__()
        self.net = nn.Sequential(
            nn.Conv2d(1, 12, 5, stride=2, padding=2),
            nn.ReLU(),
            nn.Conv2d(12, 24, 5, stride=2, padding=2),
            nn.ReLU(),
            nn.Conv2d(24, 24, 5, padding=2),
            nn.ReLU(),
            nn.Conv2d(24, 3, 1),
        )

    def __call__(self, x):
        return self.net(x.astype(mx.float32) / 127.5 - 1)


def locate(m, im):
    x = mx.array(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)[None, :, :, None])
    out = m(x)[0]
    i = mx.argmax(out[:, :, 0]).item()
    j, k = divmod(i, out.shape[1])
    dx, dy = out[j, k, 1:].tolist()
    return (k + dx) * 4, (j + dy) * 4, mx.softmax(out[:, :, 0].reshape(-1))[i].item()


def gate_model():
    return nn.Sequential(nn.Linear(5, 24), nn.ReLU(), nn.Linear(24, 1))


@lru_cache(maxsize=1)
def weights(refined):
    root = Path.home() / ".dsh/team-game/training/buttons226"
    model, gate = Ground(), gate_model()
    model.load_weights(str(root / "head226.safetensors"))
    cursor = None
    if refined:
        cursor = Cursor()
        cursor.load_weights(str(root / "cursor.safetensors"))
        cursor.eval()
    gate.load_weights(
        str(root / ("click_refined.safetensors" if refined else "click226.safetensors"))
    )
    model.eval()
    gate.eval()
    return model, gate, cursor


def propose(tower, frame, label):
    if label not in names:
        return None
    refined = (Path.home() / ".dsh/team-game/training/buttons226/refined").is_file()
    model, gate, cursor = weights(refined)
    with Image.open(frame) as image:
        w, h = image.size
        z = encode(tower, image)[None]
        confidence = mx.sigmoid(gate(features(model, z)))[
            0, names.index(label), 0
        ].item()
        if not confidence >= 0.85:
            return None
        points = next(decode(model, z))
        tx, ty, _ = points[names.index(label)]
        px, py, _ = points[-1]
        if cursor is not None:
            bgr = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2BGR)
            x, y, _ = locate(cursor, bgr)
            px, py = x * W / w, y * H / h
    return dict(
        mouse=dict(
            dx=round(round(tx - px) * w / W), dy=round(round(ty - py) * h / H), wheel=0
        ),
        keys_33ms=[["LB"], [], [], [], [], []],
    )


def _text_view(frame, marked, raw_frame):
    """Use the original capture only if replaying our cursor exactly recreates the overlay."""
    from team_runtime import paired_button_paths
    pair = paired_button_paths(frame, raw_frame)
    if not pair or marked is None:
        return marked
    try:
        from florr_actor import draw_cursor

        # Check dimensions before decoding a second full image.
        with Image.open(pair[0]) as src:
            if src.format != "PNG" or src.size != (marked.shape[1], marked.shape[0]):
                return marked
        raw = cv2.imread(pair[0])
        if raw is None or raw.shape != marked.shape:
            return marked
        changes = cv2.bitwise_not(cv2.inRange(cv2.absdiff(marked, raw), (0,)*3, (0,)*3))
        x, y, w, h = cv2.boundingRect(changes)
        # draw_cursor has strokes spanning -2..17 in each axis. A background
        # of the same colour can hide part of a stroke. Check all alignments
        # that could cover the changed region, including clipped edges.
        if not (4 <= w <= 20 and 4 <= h <= 20):
            return marked
        left, top = max(x-20, 0), max(y-20, 0)
        patch = np.s_[top:y+h+20, left:x+w+20]
        before, after = raw[patch], marked[patch]
        for j in range(max(y+h-18, 0), min(y+3, raw.shape[0])):
            for i in range(max(x+w-18, 0), min(x+3, raw.shape[1])):
                expected = before.copy()
                draw_cursor(expected, (i-left, j-top))
                if np.array_equal(expected, after):
                    return raw
    except (OSError, ValueError, TypeError, ImportError, cv2.error, Image.DecompressionBombError):
        pass
    return marked


def _word_proposal(directory, cursor, frame, marked, raw_frame, label):
    if (directory / "glyph31_enabled").is_file():
        try:
            from word_actor import action, load
            model = load(directory / "glyph31.safetensors")
        except (ImportError, ValueError, OSError, RuntimeError, KeyError, TypeError) as error:
            load_error = type(error).__name__
        else:
            view = _text_view(frame, marked, raw_frame)
            cmd, info = action(model, cursor, view, marked, label, threshold=.995)
            return cmd, dict(info, reader="glyph31", splitFrame=view is not marked)
    else:
        load_error = None
    from glyph_actor import action, load
    cmd, info = action(load(directory / "glyph.safetensors"), cursor, marked, marked,
                       label, threshold=.995)
    if load_error:
        info = dict(info, glyph31Error=load_error)
    return cmd, info


@lru_cache(maxsize=1)
def _pointer_heads(folder):
    from link_reader import Link, MenuGate
    nets = Link(), MenuGate(), Cursor()
    for net, name in zip(nets, ('offset', 'menu', 'cursor36')):
        net.load_weights(str(folder / (name + '.safetensors')))
        net.eval()
    return nets


def trained_menu(tower, raw, marked, label, folder):
    """Read the requested word with Lumine2's learned no-target and position heads."""
    import link_reader as link
    from policy38_live import isolate

    pointer, menu, cursor = _pointer_heads(folder)
    rgb = link.pixels(raw)
    z = link.encode(tower, rgb)
    logits = menu(link.pool(z)[None])[0]
    choice = int(mx.argmax(logits).item())
    details = dict(reader='pointer41', selected=choice)
    from localize41 import decode_gesture, refine
    gesture = decode_gesture(folder, logits, link.menu.index(label) + 1)
    if not any(gesture['keys']) and not gesture['wheel']:
        return None, dict(details, reason='no_match')
    scores, offsets = pointer(mx.array(rgb)[None], z[None])
    h, w = raw.shape[:2]
    [(x, y, score)] = link.decode(np.asarray(scores[0]), np.asarray(offsets[0]),
                                  [link.roles.index(label)], w, h)
    x, y = refine(folder / "local.safetensors", raw, x, y)
    view = isolate(raw, marked)
    if view is None:
        raise ValueError('inconsistent cursor overlay')
    u, v, certainty = locate(cursor, view)
    if not np.isfinite([x, y, u, v]).all():
        raise ValueError('invalid displacement')
    action = dict(mouse=dict(dx=round(x-u), dy=round(y-v), wheel=gesture['wheel']),
                  keys_33ms=gesture['keys'])
    return action, dict(details, score=score, cursorConfidence=certainty)


def propose_menu(tower, frame, label, *, raw_frame=None):
    """Reuse the active tower. Never supply coordinates, game state, or a box."""
    directory = Path.home() / ".dsh/team-game/training/visual_actions"
    primary, info = None, {}
    if label in ("开始", "继续", "确定"):
        im = cv2.imread(str(frame))
        learned = directory.parent / 'tune41'
        if raw_frame and (learned / 'enabled').is_file():
            raw = _text_view(frame, im, raw_frame)
            return trained_menu(tower, raw, im, label, learned)
        policy = directory.parent / "policy38"
        if raw_frame and (policy / "enabled").is_file():
            try:
                from policy38_live import predict as read_word
                raw = _text_view(frame, im, raw_frame)
                return read_word(policy, raw, im, label)
            except (ImportError, ValueError, OSError, RuntimeError, TypeError, KeyError) as error:
                return None, dict(reader="conditional38", reason=type(error).__name__)
        if (directory / "enabled").is_file():
            try:
                from link_reader import predict
                primary, info = predict(tower, im, label, directory)
            except (ImportError, ValueError, OSError, RuntimeError, KeyError) as error:
                info = {"reason": type(error).__name__}
        if (directory / "glyph_enabled").is_file():
            try:
                _, _, cursor = weights(True)
                cmd, word = _word_proposal(directory, cursor, frame, im, raw_frame, label)
                if cmd and cmd.get("act") and cmd.get("drag") is None:
                    secondary = dict(mouse=dict(dx=cmd["dx"], dy=cmd["dy"], wheel=0),
                                     keys_33ms=[["LB"], [], [], [], [], []])
                    if primary is None:
                        return secondary, dict(word, fallbackReason=info.get("reason"))
                    # Both packets are predicted independently from the same
                    # image. Execution may only validate them unchanged.
                    info["alternate"] = dict(action=secondary, diagnostics=word)
            except (ImportError, ValueError, OSError, RuntimeError, KeyError) as error:
                info["alternateError"] = type(error).__name__
        if primary is not None:
            return primary, info
    action = propose(tower, frame, label)
    return action, dict(reader="head226", reason="proposed" if action else "abstained",
                        fallbackReason=info.get("reason"))
