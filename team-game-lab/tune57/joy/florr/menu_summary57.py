"""Public menu events, trimmed to screen categories, model and timings only."""
from pathlib import Path
import json
def menus(folder):
 keys="event s state accepted rechecked choice plan_ms worker_ms reader ok click native_ms why".split()
 rows=[]
 for line in (folder/'events.jsonl').read_text().splitlines():
  r=json.loads(line)
  if r['event'].startswith('menu_')or r['event']=='stop':
   rows.append({k:r[k]for k in keys if k in r})
 return rows
if __name__=="__main__":
 print(json.dumps({i:menus(Path(f'Bpair{i}'))for i in [1,3,4,5,6,7]},indent=2))
