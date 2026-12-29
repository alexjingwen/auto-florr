"""Use separate metrics for validation sessions and derived perturbations."""

from fit import split, evaluate
from word_actor import load
from env30 import guard
import sys

guard(True)
for names in [
    ["oldtrain", "oldvariety", "train", "more"],
    ["zoomtrain", "zoommore"],
    ["wide"],
]:
    _, val = split(names)
    for model in sys.argv[1:]:
        print(names, model, dict(evaluate(load(model), *val)))
