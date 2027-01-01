"""Public checks, no AutoPlay, model, inventory, account, or network access required."""
import json,sys,hashlib
from pathlib import Path
import score57
from experiment import inventory57
sys.path.insert(0,"experiment")
import audit57
import strict57
def read(p):return json.loads(Path(p).read_text())
for name,n in (("warm",2),("dropwarm",3),("results",3)):
 p=Path(name)
 report=score57.score(p)
 assert report["completed"]==n and json.loads(json.dumps(report))==read(p/"summary.json")
 inv=inventory57.summary(p)
 assert strict57.evaluate(p)==read(p/"strict.json")
 assert inv==read(p/"gear.json")
 print(name,n,inv["steps"])
p=Path("results")
assert audit57.audit(read(p/"rollouts.json"))==read(p/"sample.json")
meta=read(p/"expected.json")
sha=lambda f:hashlib.sha256(f.read_bytes()).hexdigest()
assert sha(p/"adapter.npz")==meta["adapter_sha256"]==read(p/"active.json")["sha"]
assert sha(Path("../tune56/context/candidate4.npz"))==meta["parent_sha256"]
r=read(p/"report.json")
assert r["selected"]==meta["candidate"] and "final"in r
print("Evidence OK",r["selected"])
