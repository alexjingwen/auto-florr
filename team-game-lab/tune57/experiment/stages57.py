"""Report actual actions, net quantity at next decision and how often the commander continued its own proposal."""
from collections import Counter
import json,sys,math
from pathlib import Path
import track
rr=track.read();a=track.boundaries(rr)
def count(start,end):
 plans={};tags=Counter()
 for i in range(start,end):
  r=rr[i];role=r['roles']['A']
  s=role.get('policyStats')or{};stage=s.get('presentation')
  if not stage:continue
  if stage not in plans:plans[stage]=dict(n=Counter(),chosen=Counter(),proposal=Counter(),seconds=[],drops=Counter(),decrease=Counter(),recovered=Counter())
  p=plans[stage];t=p["n"];t["steps"]+=1;p['seconds'].append(s['seconds'])
  verb=role.get("text","").split(' ')[0][:8];goal=role.get("route")or{};k=goal.get("kind")or"free"
  p["chosen"][k]+=1
  if s.get("review"):
   p["proposal"][s["review"]]+=1
   t["review"]+=1;t["same"]+=int(verb==s["review"])
  if k!="discard":continue
  name=goal['name'];amount=goal['amount'];p["drops"][name]+=amount
  t["single_amount" if amount==1 else "multi_amount"]+=1
  delta=r['results']['A'].get("delta")or{}
  t['confirmed']+=delta.get(name)==-amount
  if i+1>=min(end,len(rr)):continue
  w=rr[i+1];old=(r.get("preInventory")or{}).get("A");new=(w.get("preInventory")or{}).get("A")
  if new is not None and old is not None:
   diff=old.get(name,0)-new.get(name,0)
   t['observed_next']+=1
   if diff<=0:t['restored']+=1;p['recovered'][name]+=1
   else:t['retained']+=1;p["decrease"][name]+=diff
  if r['inventoryFree']['A']==0:
   t['full']+=1;t['open_next']+=int((w['inventoryFree']['A']or 0)>0)
 for k,p in plans.items():
  values=sorted(p.pop("seconds"))
  p["planner_p50_p95"]=[round(values[math.ceil(q*len(values))-1],3)for q in (.5,.95)]
 return plans
result=dict(before=count(0,a[0]),record=count(a[0],a[3]if len(a)>3 else len(rr)))
print(json.dumps(result,ensure_ascii=False,indent=2,sort_keys=True))
