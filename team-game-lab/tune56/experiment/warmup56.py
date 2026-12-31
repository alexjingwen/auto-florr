from pathlib import Path
import json
import track, score56, extract56

track.zero = int(Path("warmup/started").read_text())
track.root = Path("warmup/turns")
dst = Path("interrupted")
rows, marks, ev = extract56.export(dst, cycles=1)
a = score56.score(dst, live=True)["cycles"][0]
print(
    len(rows),
    len(ev),
    [(k, a[k]["deaths"], a[k]["online"], a[k]["seconds"]) for k in a],
)
print({k: v for k, v in a["whole"].items() if k.startswith("craft_")})
Path("results/interrupted.json").write_text(
    json.dumps(a, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
)
