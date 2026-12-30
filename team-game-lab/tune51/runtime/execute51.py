"""Dispatch survey and comparison as different objectives."""


def update(live, k, path, im, obs, capture, move, cfg):
    if cfg.get("step") == "investigate":
        from inspect51 import inspect

        return inspect(live, k, path, im, obs, capture, move, cfg)
    from review51 import evaluate

    return evaluate(live, k, path, im, obs, capture, move, cfg)
