from pathlib import Path
import json,time,math,sys
def stats(v):
 if not v:return None
 return dict(samples=len(v),span=round(v[-1]["t"]-v[0]["t"]),pressure=sorted(set(r['pressure'] for r in v)),
  peak_wired_gib=max(r['wired']for r in v),disk_low_gib=min(r['disk']for r in v),
  swap_mib=[v[0]['swap'],max(r['swap']for r in v),v[-1]['swap']],
  load=[sorted(r['load']for r in v)[math.ceil(len(v)*f)-1] for f in (.5,.95,1)],over_90=sum(r['load']>=.90 for r in v))
if __name__=="__main__":
 rows=[json.loads(line)for line in Path('dense.jsonl').read_text().splitlines()if line.startswith('{')]
 out={'recorded':stats(rows)}
 for tag in ('warm','dropwarm','live'):
  if not Path(tag,'results','summary.json').is_file():continue
  sys.path[:0]=[str(Path(tag).resolve())]
  import os
  os.chdir(tag)
  for m in ['track','extract56']:sys.modules.pop(m,None)
  import track,extract56
  turns=track.read();a=track.boundaries(turns)
  n=json.load(open("results/summary.json"))['completed']
  x,y=[extract56.boundary(turns[i-1],turns[i],0)for i in [a[0],a[n]]]
  source=rows if tag!='live' else [json.loads(line)for line in Path('resource.jsonl').read_text().splitlines()if line.startswith('{')]
  out[tag]=stats([v for v in source if x<=v['t']<y])
  os.chdir('..')
  sys.path.pop(0)
 print(json.dumps(out,indent=2))
