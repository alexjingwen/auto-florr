"""Lumine2 joint visual action policy, evaluated on the owning MLX worker."""

import hashlib
import json
import time
from pathlib import Path
import cv2
import mlx.core as mx
import mlx.nn as nn
import numpy as np
import button_actor as B
import link_reader as L
import word_actor as W
from florr_actor import draw_cursor
from lumine_protocol import parse_action
from localize41 import patch, load, SIDE
from policy38_live import isolate

HOME = Path.home() / ".dsh/team-game/training"
WORDS = ["", *L.roles, *W.PANEL_WORDS]


def text(prompt):
    # Feature hashing is independent of task, keyboard vocabulary and goal language.
    vector = np.zeros(1536, np.float32)
    for n in (1, 2, 3):
        for j in range(len(prompt) - n + 1):
            h = hashlib.blake2s(prompt[j : j + n].encode(), digest_size=4).digest()
            vector[int.from_bytes(h, "little") % len(vector)] += 1
    return vector / (np.linalg.norm(vector) + 1e-6)


def similar(prompt, words):
    # Unigram and bigram similarities. No term is assigned any action.
    def grams(s, n):
        return set(s[i : i + n] for i in range(len(s) - n + 1))

    return np.array(
        [
            [
                len(grams(w, n) & grams(prompt, n)) / max(1, len(grams(w, n)))
                for n in (1, 2)
            ]
            for w in words
        ],
        np.float32,
    )


class Vision:
    def __init__(self, tower):

        self.v = tower
        self.c = B.Cursor()
        self.c.load_weights(str(HOME / "visual_actions/cursor.safetensors"))
        self.g = L.Link()
        self.g.load_weights(str(HOME / "tune41/offset.safetensors"))
        self.c.eval()
        self.g.eval()
        self.word = W.load(
            HOME / "policy38/glyph32.safetensors", expanded=True, wide=True
        )

    def features(self, im, marked):
        h, w = im.shape[:2]
        rgb = L.pixels(im)
        z = L.encode(self.v, rgb)
        a, b = self.g(mx.array(rgb)[None], z[None])
        scores, delta = np.asarray(a[0]), np.asarray(b[0])
        coords = L.decode(scores, delta, range(len(L.roles)), w, h)
        # Keep every visual channel; no confidence veto, string routing or fallback.
        labels = W.PANEL_WORDS
        words = np.zeros((len(labels), 3))
        parts = list(W.proposals(im, whole=True, wide=True))
        if parts:
            tiles, positions = zip(*parts)
            p, d = W.classify(self.word, np.stack(tiles))
            indices = p.argmax(axis=0)
            for i, j in enumerate(indices):
                x, y, height = positions[j]
                u, v = d[j]
                words[i] = [x + height * u, y + height * v, p[j, i]]
        x, y, _ = B.locate(self.c, marked)
        hypotheses = np.vstack(([[x, y, 1]], coords, words))
        offsets = np.rint(hypotheses[:, :2] - np.array([x, y])).astype("i")
        conf = hypotheses[:, 2].astype("f")
        conf[1 : 1 + len(coords)] /= 10
        return offsets, conf, np.asarray(L.pool(z).astype(mx.float32))


class Ranker(nn.Module):
    def __init__(self, width, gestures):
        super().__init__()
        self.context_proj = nn.Linear(width, 96)
        self.token = nn.Linear(len(WORDS) + 7, 64)
        self.joint = nn.Linear(160, 64)
        self.out = nn.Linear(64, gestures)
        self.skip = nn.Linear(96, gestures)
        self.attend = nn.Linear(64, 1)

    def __call__(self, locations, state):
        context = nn.gelu(self.context_proj(state))
        l = nn.gelu(self.token(locations))
        u = mx.repeat(context[:, None], locations.shape[1], axis=1)
        features = nn.gelu(self.joint(mx.concatenate((u, l), axis=-1)))
        return (
            self.out(features) + self.skip(context)[:, None] + self.attend(features)
        ).reshape(len(state), -1)


def normalize(x, mean, std):
    return mx.concatenate(
        [x[:, :-4096], mx.clip((x[:, -4096:] - mean) / std, -5, 5) * 0.045], axis=-1
    )


def inputs(off, conf, z, prompt, augment=False, refined=False):
    sim = similar(prompt, WORDS)
    distances = np.linalg.norm(off, axis=1)
    proximity = np.log1p(distances) if augment else []
    if refined:
        # Keep motion cues on a comparable scale with the learned visual scores.
        proximity = np.exp(-distances / (np.mean(distances) + 1e-5) * 10) * 3
    return (
        np.c_[
            np.eye(len(WORDS)),
            conf,
            sim,
            conf[:, None] * sim,
            np.linalg.norm(off, axis=1) / 900,
        ].astype("f"),
        np.r_[
            text(prompt) * 15,
            proximity,
            conf,
            sim.flatten(),
            (conf[:, None] * sim).max(axis=0) * 3,
            z,
        ].astype("f"),
    )


def features(off, c, z, p, pan):
    loc, x = inputs(off, c, z, p, True, True)
    d = np.rint(text(p) @ pan).astype("i")
    out = np.zeros((len(loc) + 1, loc.shape[1] + 1), dtype="f")
    out[:-1, :-1] = loc
    out[-1, -1] = 1
    return out, x, np.vstack((off, d))


class Policy:
    def __init__(self, tower, directory):
        self.vision = Vision(tower)
        self.directory = directory
        marker = directory / "enabled"
        self.reader = (marker.read_text().strip() if marker.is_file() else "") or directory.name
        self.vocab = json.loads((directory / "extended.json").read_text())
        self.norm = mx.load(str(directory / "visual_norm.safetensors"))
        self.pan = np.load(directory / "balance_pan.npy")
        weights = mx.load(str(directory / "policy.safetensors"))
        self.net = Ranker(weights["context_proj.weight"].shape[1], len(self.vocab))
        self.net.load_weights(list(weights.items()))
        self.net.eval()
        self.cursor = B.Cursor()
        self.cursor.load_weights(str(HOME / "tune41/cursor36.safetensors"))
        self.cursor.eval()
        self.refiner = load(HOME / "tune41/local.safetensors")

    def infer(self, frames, prompt, local):
        start = time.monotonic()
        im = cv2.imread(frames[0])
        if im is None:
            raise ValueError("Missing observation")
        if len(frames) == 2:
            marked = cv2.imread(frames[-1])
            if marked is None or im.shape != marked.shape:
                raise ValueError("Invalid pointer view")
        else:
            marked = im.copy()
            draw_cursor(marked, [im.shape[1] // 2, im.shape[0] // 2])
        off, c, z = self.vision.features(im, marked)
        if local:
            clean = isolate(im, marked)
            if clean is None:
                raise ValueError("Inconsistent pointer overlay")
            point = np.array(B.locate(self.vision.c, marked)[:2])
            cursor = np.array(B.locate(self.cursor, clean)[:2])
            points = off[1:] + point
            patches = np.stack([patch(im, x, y) for x, y in points])
            delta = np.asarray(self.refiner(mx.array(patches))) * SIDE
            off[1:] = np.rint(points + delta - cursor).astype(int)
        loc, x, vectors = features(off, c, z, prompt, self.pan)
        scores = self.net(
            mx.array(loc[None]), normalize(mx.array(x[None]), **self.norm)
        )
        pos, k = divmod(mx.argmax(scores).item(), len(self.vocab))
        dx, dy = vectors[pos].tolist()
        keys = json.loads(self.vocab[k])
        raw = (
            "<|action_start|>"
            + "<|action_sep|>".join([f"{dx} {dy} 0", *[" ".join(row) for row in keys]])
            + "<|action_end|>"
        )
        return dict(
            raw=raw,
            action=parse_action(raw),
            parseError=None,
            frames=len(frames),
            inferSec=time.monotonic() - start,
            diagnostics=dict(
                reader=self.directory.name,
                local=local,
                peakGiB=round(mx.get_peak_memory() / 2**30, 3),
            ),
        )


def install(server):
    """Reuse the resident visual encoder. Explicit modes keep their own contracts."""
    from compact_act_server import check_memory

    base = server.infer
    policy = None

    def infer(frames, instruction, history, max_tokens, mode, temperature):
        nonlocal policy
        if mode != "Action44":
            return base(frames, instruction, history, max_tokens, mode, temperature)
        check_memory()
        if history or len(frames) not in (1, 2):
            raise ValueError(
                "Expected one current frame with an optional cursor overlay"
            )
        if policy is None:
            policy = Policy(server.MODEL.vision_tower, HOME / "general44")
        result = policy.infer(frames, instruction, local=True)
        result["diagnostics"]["reader"] = policy.reader
        return result

    server.infer = infer
