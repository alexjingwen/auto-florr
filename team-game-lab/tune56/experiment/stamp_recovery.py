import os, collections, json, track
from pathlib import Path

rr = track.read()
a = track.boundaries(rr)
if a:
    rr = rr[a[0] : a[3] if len(a) > 3 else len(rr)]
plans = [
    r["roles"]["A"]
    for r in rr
    if r.get("plannerSeconds") is not None and not r["roles"]["A"].get("urgent")
]
d = collections.Counter()
for r in plans:
    s = r.get("policyStats") or {}
    d[(s.get("presentation"), s.get("adapter"))] += 1
print(
    "planner",
    len(plans),
    [(key[0], str(key[1])[:9], count) for key, count in d.items()],
)
if len(a) >= 4:
    h = json.load(open("../results/model.json"))["adapter_sha256"]
    assert len(plans) > 0
    stamp = dict(
        sha=h,
        plans=len(plans),
        confirmed=d[("recovery", h)],
        unverified=len(plans) - d[("recovery", h)],
    )
    Path("results/active.json").write_text(json.dumps(stamp, indent=2))
