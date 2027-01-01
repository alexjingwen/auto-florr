"""Public time-aligned receipts from isolated runs. Do not equate FPS and decisions."""
import json,sys,collections,math
from pathlib import Path
def read(p):return json.loads(p.read_bytes())
def export(p):
 q=read(p/'summary.json')
 seq=[x for x in map(json.loads,(p/'trace.jsonl').read_text().splitlines())if x['event']=='step']
 log=p/'home/.dsh/team-game/logs/actor-turns.jsonl'
 rows=[x for x in map(json.loads,log.read_text().splitlines())if x.get("game")=="minecraft" and x.get('roles')]
 assert len(seq)==len(rows)==q["records"]
 t=seq[0]['capture']
 output=[]
 for x,y in zip(seq,rows):
  role=y['roles']['A']
  route=role.get('route')or{}
  r=(y.get('results')or{}).get("A")or{}
  k=route.get('kind');name=route.get('name')
  delta=r.get('delta')or{}
  ok=isinstance(r.get('status'),dict)and r['status'].get('ok')
  ms=x.get('feedback')or x.get('ack')
  output.append(dict(feedback=round((ms-t)/1000,4),status=x['status'],kind=k,
    planned=role.get('policy')=='qwen56',wood=sum(v for k,v in delta.items()if k.endswith(('_log','_stem'))),
    picked=int(bool(ok and k=='gather'and name and name.endswith(('_log','_stem'))and delta.get(name,0)>0)),
    input=bool((y.get('inputs')or{}).get('A')),death=r.get('status')=='respawned'))
 return dict(start=q['meta']['start_hash'],adapter=q['meta']['adapter'],seconds=q['seconds'],rows=output)
def compare(runs):
 m,n=runs.values()
 assert m['start']==n['start'] and m['adapter']==n['adapter']
 T=min(m['seconds'],n['seconds'])
 out={'seconds':T}
 for k,r in runs.items():
  visible=[x for x in r['rows']if x['feedback']<=T]
  out[k]=dict(steps=len(visible),**{key:sum(int(x[key])for x in visible)for key in ('wood','picked','planned','input','death')},status=collections.Counter(x['status']for x in visible))
 return out
if __name__=="__main__":
 if len(sys.argv)>1:
  pairs={k:export(Path('runs')/k)for k in sys.argv[1:]}
  Path("window.json").write_text(json.dumps(pairs,indent=2,allow_nan=False))
 else:pairs=read(Path('window.json'))
 print(json.dumps(compare(pairs),indent=2))
