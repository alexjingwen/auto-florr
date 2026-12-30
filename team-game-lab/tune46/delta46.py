"""Re-evaluate post-deployment observations. Collect a conservative difference list."""

from dataset46 import cache, records, T
from run44 import model, parse_action
from learn44 import Candidate
from final44 import features_at
from collections import Counter
import json

tags = ["replay44-46-" + k for k in ("16", "t5", "t10", "t20")]


def test():
    m = model()
    policies = Candidate(m, tags)
    counts = Counter()
    with (T / "differences.jsonl").open("w") as f:
        for r in records("run3"):
            for name, out in policies.decode(*features_at(cache(r)), r["goal"]).items():
                a = parse_action(out)
                if a != r["action"]:
                    counts[name] += 1
                    print(
                        json.dumps(
                            dict(
                                model=name,
                                id=r["id"],
                                old=r["action"],
                                new=a,
                                prompt=r["goal"],
                            ),
                            ensure_ascii=False,
                        ),
                        file=f,
                    )
                    print(
                        name,
                        r["id"],
                        r["goal"],
                        r["action"]["keys_33ms"][0],
                        a["keys_33ms"][0],
                    )
    print(counts)


if __name__ == "__main__":
    test()
