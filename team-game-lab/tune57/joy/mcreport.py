"""Rescore local unredacted trials. Report only anonymous aggregate game metrics and durations."""
from pathlib import Path
from collections import Counter
import math,json,sys
def q(data):
 x=sorted(data)
 return [round(x[math.ceil(p*len(x))-1],2)for p in (.5,.95)] if x else []
def analyse(path):
 src=json.loads((path/'summary.json').read_text())
 trace=list(map(json.loads,(path/'trace.jsonl').read_text().splitlines()))
 rows=[s for s in map(json.loads,(path/'home/.dsh/team-game/logs/actor-turns.jsonl').read_text().splitlines()) if s.get('roles')and s.get('game')=='minecraft']
 steps=[r for r in trace if r['event']=='step']
 duration=src['seconds']
 assert len(rows)==len(steps)==src['meta']['steps']
 counts=Counter(r['status'] for r in steps)
 seen=set()
 for e in steps:
  if e.get('infer') is not None:seen.add(e['frame'])
 fields=sorted({k for r in steps for k in r if k.endswith('Ms')})
 a=Counter();materials=Counter();motion=damage=0.;last=None;held=set()
 for r,t in zip(rows,steps):
  def at(key):return (r.get(key)or{}).get('A')
  result=at('results')or{};info=result.get('status')or{}
  role=at('roles')or{};packet=at('packets')or{}
  a['empty']+=not at('inputs')
  a['visual']+=t.get('infer') is not None
  a['urgent']+=bool(role.get('urgent'))
  a['qwen']+=role.get('policy')=='qwen56'
  a['fallback']+=int(bool(role.get('policyFallback')))
  a['attack_intent']+=int(any('LB' in keys for keys in packet.get('keys',[])))
  if 'hit'in result:
   a['hit_feedback']+=1
   a['verified_hit']+=int(bool(result.get('hit')))
  start,end=at('start'),at('end')
  if start and end and info!='respawned':
   move=math.hypot(start['x']-end['x'],start['z']-end['z'])
   motion+=move
   a['moved']+=move>.15
  goal=role.get('route')or{}
  kind=goal.get('kind')
  delta=result.get('delta')or{}
  if kind:
   a['try_'+kind]+=1
   ok=isinstance(info,dict)and info.get('ok')
   if kind=='craft':ok=ok and delta.get(goal.get('name'),0)>0
   if kind=='gather':
    ok=ok and delta.get(goal.get('name'),0)>0
    materials.update({k:v for k,v in delta.items()if v>0})
   a['ok_'+kind]+=int(bool(ok))
  hp=at('health')
  if hp is not None and last is not None and hp<last:
   a['hp_loss_intervals']+=1;damage+=last-hp
  if hp is not None:last=hp
 if not a['hit_feedback']:a['verified_hit']=None
 mem=json.loads((path/'memory.json').read_text())
 f=[r['firstInput'] for r in steps if 'firstInput'in r]
 p=list(map(json.loads,(path/'perf.jsonl').read_text().splitlines())) if (path/'perf.jsonl').exists()else []
 plans=[r for r in trace if r['event']=='plan']
 return dict(**src['meta'],seconds=duration,deaths=src['deaths'],status=counts,
    measured_hp_lost=round(damage,2),motion=round(motion,3),motion_per_s=round(motion/duration,3),materials=materials,
    stats=a,plans=Counter(r['status']for r in plans),plan_ms=q([r['planMs']for r in plans if 'planMs'in r]),
    fresh_visual_hz=round(len(seen)/duration,3),distinct_visual_frames=len(seen),first_input_hz=round(len(f)/duration,3),
    first_gap_ms=q([y-x for x,y in zip(f,f[1:])]),empty_fraction=round(a['empty']/len(rows),4),
    stale_fraction=round(counts['stale']/len(steps),4),prefetch_used=sum(bool(s.get('prefetchUsed'))for s in steps),
    abandoned=sum(bool(s.get('prefetchDiscarded'))for s in steps),nonzero_infer_overlap=sum(s.get('inferOverlapMs',0)>0 for s in steps),
    p50_p95_ms={k:q([s[k]for s in steps if k in s and type(s[k]) in (int,float)])for k in fields},
    model_p50_p95_ms={k:q([s[k]for s in p if k in s])for k in sorted({k for s in p for k in s if k.endswith('_ms')})},
    peak_load=max(r['load']for r in mem),peak_wired_gib=max(r['wired']for r in mem),system_pressure=sorted(set(r['pressure']for r in mem)))
if __name__=='__main__':
 runs=Path(sys.argv[1]if len(sys.argv)>1 else 'runs')
 report={r.parent.name:analyse(r.parent)for r in sorted(runs.glob('*/summary.json'))}
 print(json.dumps(report,indent=2,allow_nan=False))
