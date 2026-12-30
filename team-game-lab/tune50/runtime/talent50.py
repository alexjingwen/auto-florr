"""Separate evidence acquisition, decision, gesture and receipt."""

from growth50 import digest, record
from equip50 import idle


def assess(live, k, path, im, obs, capture, move, cfg):
    if not cfg.get("act"):
        from talent49 import extract

        review = extract(path)
        record(
            "talent_evidence",
            evidence=review,
            file=digest(path),
            balance=obs.get("points"),
            lit=obs.get("lit"),
        )
        return idle(live, cfg, "已检查天赋信息")
    from node50 import propose

    return propose(live, k, path, im, obs, capture, move, cfg)
