import json
import time
import sys


def get(path="events.jsonl"):
    for row in open(path):
        try:
            yield json.loads(row)
        except ValueError:
            pass


if __name__ == "__main__":
    for a in [
        a
        for a in get()
        if a.get("op") not in ("frame", "send", "battle", "acted", "guide50")
    ][-int(sys.argv[1] if len(sys.argv) > 1 else 6) :]:
        print(
            time.strftime("%H:%M:%S", time.localtime(a["t"])),
            a["op"],
            {
                k: v
                for k, v in a.items()
                if k
                not in (
                    "t",
                    "op",
                    "phase",
                    "before",
                    "diagnostics",
                    "plan",
                    "seconds",
                    "trace",
                    "balance",
                    "cursor",
                    "role",
                    "goal",
                    "main",
                    "proof",
                )
            },
            a.get("proof", {}).get("name", ""),
        )
