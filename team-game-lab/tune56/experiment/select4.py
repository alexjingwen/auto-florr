"""Deployment choice fixed before the fourth batch. Test and challenge data are excluded."""

from pathlib import Path
import json


def select(z):
    x = {r["name"]: r for r in z["metrics"]}
    base = x["parent"]

    def value(r):
        a, b = r["train"], r["dev"]
        return (
            b["hits"] / max(1, b["total"])
            - 0.1 * b["risk"]
            + b["shift"]
            + 0.25 * a["shift"]
            - 0.18 * b["kl"]
            - 0.04 * a["kl"]
        )

    viable = [
        r
        for r in z["metrics"]
        if r["name"].startswith("g")
        and r["train"]["kl"] < 0.10
        and r["dev"]["kl"] < 0.06
        and r["dev"]["groups"] >= 2
        and len(z["groups"]) >= 5
        and r["dev"]["hits"] >= base["dev"]["hits"]
        and r["dev"]["risk"] <= base["dev"]["risk"]
        and all(
            r["dev"]["per"][g][0] >= h
            for g, (h, n) in base["dev"]["per"].items()
            if g != "minecraft"
        )
        and r["dev"]["shift"] > base["dev"]["shift"]
        and value(r) > value(base)
    ]
    # Only the single optimizer checkpoint was serialized. Keep the parent if it fails.
    return dict(
        deploy="round4" if z["selected"] in [s["name"] for s in viable] else "round3",
        qualified=[s["name"] for s in viable],
        candidate=z["selected"],
        parent_score=value(base),
        candidate_score=value(x[z["selected"]]),
        dev_shift=x[z["selected"]]["dev"]["shift"],
    )


if __name__ == "__main__":
    print(
        json.dumps(select(json.loads(Path("round4/report.json").read_text())), indent=2)
    )
