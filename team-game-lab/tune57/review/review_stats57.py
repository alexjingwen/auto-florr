"""Re-score the separate review test. Inputs count acknowledgements from the client."""
import json,sys,collections,os,math
from pathlib import Path
def series(rr):
 out=[]
 for r in rr:
  def get(k):return (r.get(k)or{}).get("A")
  role=get('roles')or{};policy=(role.get('policyStats')or{}) if r.get('plannerSeconds')is not None and not role.get('urgent') else {}
  result=get('results')or{};status=result.get("status")
  if not isinstance(status,dict):status={}
  delta=result.get('delta')or{}
  route=role.get('route')or{}
  action=route.get('kind')or('urgent'if role.get('urgent')else 'delegate'if role.get('delegated')else role.get('task')or'?')
  out.append(dict(step=len(out)+1,seconds=round(r['time']-rr[0]['time'],2),window=policy.get('observed'),policy=policy.get('presentation'),review=policy.get('review'),blocked=policy.get("blocked"),input=int(bool(get('inputs'))),moved=round(math.hypot(*[get('start')[k]-get('end')[k]for k in ('x','z')]),2)if get('start') and get('end')else None,action=action,item=route.get('name'),hp=get('health'),free=get('inventoryFree'),ok=status.get('ok'),delta=delta,night=(get('safety')or{}).get('night'),matched_review=bool(policy.get('review')and (role.get('text','').partition(' ')[0]==policy['review'] or (action=='play' and not route and policy['review']=='自由操作'))),fallback=bool(role.get('policyFallback'))))
 return out
def summary(rows):
 c=collections.Counter()
 for i,r in enumerate(rows):
  c['turns']+=1
  c['planner']+=int(r['policy']in ('long57-review2','long57-history'))
  c['fallback']+=r['fallback']
  c['with_input']+=r['input']
  c['unsuccessful']+=int(r['ok']is False)
  c['blocked']+=int(bool(r['blocked']))
  c['reviewed_after_failures']+=int(bool(r['blocked']and r['review']))
  c['review_matched_after_failures']+=int(bool(r['blocked']and r['matched_review']))
  c['blocked_then_input']+=int(bool(r['blocked']and r['input']))
  c['gain_log']+=sum(max(0,n)for k,n in r['delta'].items()if k.endswith(('_log','_stem')))
  c['loss_log']+=sum(max(0,-n)for k,n in r['delta'].items()if k.endswith(('_log','_stem')))
  c['open_after_drop']+=int(r['action']=='discard' and r['free']==0 and i+1<len(rows) and (rows[i+1]['free']or 0)>0)
  c['ack_gather_wood']+=int(bool(r['action']=='gather'and r['ok'] and (r['item']or'').endswith(('_log','_stem')) and r['delta'].get(r['item'],0)>0))
  c['discard']+=int(r['action']=='discard')
  c['no_input_gather']+=int(r['action']=='gather'and not r['input'])
 return dict(actions=collections.Counter(r['action']for r in rows),blocked_review=collections.Counter(r['review'] for r in rows if r['review']and r['blocked']),metrics=c)
if __name__=="__main__":
 if len(sys.argv)>1:
  import track
  rr=track.read()
  if not rr:sys.exit(1)
  data=series(rr)
  Path(sys.argv[1]).write_text(json.dumps(data,ensure_ascii=False,indent=2))
 else:data=json.load(open("review.json"))
 print(json.dumps(summary(data),ensure_ascii=False,indent=2))
