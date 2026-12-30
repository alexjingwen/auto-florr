"""Re-use local replay inputs as read-only data, never replace an existing run."""

import os
from pathlib import Path


def main():
    t = Path(os.environ["T"])
    t.mkdir(exist_ok=True, mode=0o700)
    (t / "results").mkdir(exist_ok=True, mode=0o700)
    for var, inputs in [
        ("PREV", ["run1", "run2", "run3", "cache"]),
        (
            "LAST",
            ["mc" + str(i) for i in range(1, 7)]
            + ["joint.jsonl", "command_check.jsonl", "history"],
        ),
    ]:
        for name in inputs:
            path = Path(os.environ[var]) / name
            if not path.exists():
                raise FileNotFoundError(path)
            link = t / name
            if not link.exists():
                link.symlink_to(path)
            if not link.samefile(path):
                raise FileExistsError(link)


if __name__ == "__main__":
    main()
