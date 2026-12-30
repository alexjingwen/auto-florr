"""Learned subregion refinement of Lumine2's attention peak."""
from functools import lru_cache

import cv2
import mlx.core as mx
import mlx.nn as nn
import numpy as np


SIDE = 96


class Refiner(nn.Module):
    def __init__(self):
        super().__init__()
        self.layers = nn.Sequential(
            nn.Conv2d(3, 16, 5, 2, 2), nn.GELU(),
            nn.Conv2d(16, 24, 5, 2, 2), nn.GELU(),
            nn.Conv2d(24, 32, 3, 2, 1), nn.GELU(),
            nn.Conv2d(32, 48, 3, 2, 1), nn.GELU(),
            nn.Conv2d(48, 48, 3, 1, 1), nn.GELU(),
        )
        self.xy = nn.Linear(6*6*48, 2)

    def __call__(self, x):
        z = self.layers(x.astype(mx.float32)/127.5-1)
        return self.xy(z.reshape(len(x), -1))


def patch(im, x, y):
    return cv2.getRectSubPix(im, (SIDE, SIDE), (float(x), float(y)))


@lru_cache(maxsize=1)
def load(path):
    model = Refiner()
    model.load_weights(str(path))
    model.eval()
    return model


def refine(path, im, x, y):
    model = load(path)
    dx, dy = model(mx.array(patch(im, x, y)[None]))[0].tolist()
    return x + dx * SIDE, y + dy * SIDE


def conditional_features(logits, requests):
    """Condition the action decoder on the requested word and visual evidence."""
    tokens = mx.arange(logits.shape[-1])[None, :] == requests[:, None]
    probs = mx.softmax(logits, axis=-1)
    return mx.concatenate([probs, tokens.astype(probs.dtype), probs * tokens], axis=-1)


class Gesture(nn.Module):
    def __init__(self, words, actions):
        super().__init__()
        self.net = nn.Sequential(nn.Linear(words*3, 32), nn.GELU(), nn.Linear(32, actions))

    def __call__(self, logits, requests):
        return self.net(conditional_features(logits, requests))


@lru_cache(maxsize=1)
def gestures(folder):
    import json
    from link_reader import menu
    vocab = json.loads((folder/'gestures.json').read_text())
    model = Gesture(1+len(menu), len(vocab))
    model.load_weights(str(folder/'gestures.safetensors'))
    model.eval()
    return model, vocab


def decode_gesture(folder, logits, request):
    from copy import deepcopy
    model, vocab = gestures(folder)
    scores = model(logits[None], mx.array([request]))
    return deepcopy(vocab[mx.argmax(scores[0]).item()])
