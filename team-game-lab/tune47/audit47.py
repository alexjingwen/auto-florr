from cache47 import rows
from run44 import model, parse_action, is_idle
from final44 import features_at
from learn44 import Candidate, gesture
from live47 import T, TAG
from collections import Counter
import json

tags = [TAG] + [
    "replay44-47-" + k
    for k in (
        "4",
        "8",
        "16",
        "32",
        "j8",
        "j16",
        "j32",
        "j48",
        "s8",
        "s16",
        "s32",
        "s48",
        "k8",
        "k16",
        "k32",
        "k48",
    )
]


def evaluate():
    a = Candidate(model(), tags)
    totals = {k: Counter() for k in tags}
    for i in range(1, 7):
        for r in rows("mc" + str(i)):
            f = features_at(T / f"mc{i}" / f"{r['i']}.npz")
            p = r["goal"]
            for tag, raw in a.decode(*f, p).items():
                act = parse_action(raw)
                c = totals[tag]
                if tag == TAG:
                    c["parity"] += int(act == r["action"])
                c["empty"] += is_idle(act)
                hold = act["keys_33ms"] == gesture("LB", True) and not any(
                    act["mouse"].values()
                )
                if i == 1 and r["i"] >= 6:
                    c["dev"] += int(hold)
                if i == 2 and p in ("左键挖泥土", "继续左键挖泥土"):
                    c["transfer"] += int(hold)
                if i == 5:
                    c["keep"] += int(act == r["action"])
                if i == 6:
                    c["other_changed"] += int(act != r["action"])
    print(totals)
    (T / "results/mc47.json").write_text(json.dumps(totals, indent=2) + "\n")


if __name__ == "__main__":
    evaluate()
