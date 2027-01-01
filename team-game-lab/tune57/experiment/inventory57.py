"""One row per observed game turn. Discards need both a selected action and post-state evidence."""
from pathlib import Path
from collections import Counter
import csv,sys,json
def export(out,limit=3):
 import track
 rr=track.read();a=track.boundaries(rr);rr=rr[a[0]:a[limit]]
 out.mkdir(exist_ok=True,parents=True)
 rows=[]
 for index,r in enumerate(rr,1):
  def at(k,default=None):return (r.get(k)or{}).get('A',default)
  offers=at('available',[])or[]
  slot=at('roles',{});route=slot.get('route')or{}
  result=at('results',{})or{}
  name=route.get('name','')
  delta=result.get('delta')or{}
  current=at("inventory",[]) or []
  pre=at('preInventory',{})or{}
  gear=list((at('gear',{})or{}).values())
  taken=route.get('kind')=='discard'
  amt=route.get('amount',0)if taken else 0
  match=bool(taken and amt and delta.get(name)==-amt)
  later=next_free=next_pre_delta=renew=None
  counts0=at("inventoryFree")
  if taken and index<len(rr):
   after=rr[index]
   next_free=(after.get("inventoryFree") or {}).get("A")
   future=(after.get('preInventory')or{}).get("A")
   if isinstance(future,dict):next_pre_delta=future.get(name,0)-pre.get(name,0)
   if counts0 is not None and next_free is not None:
    renew=next_free-counts0
  if taken and index<len(rr):
   later=sum(qty for k,qty in rr[index]['inventory']['A']if k==name)-pre.get(name,0)
  counts=Counter(k for k,n in current if n)
  def offered(prefix):return int(any(x.startswith(prefix)for x in offers))
  rows.append(dict(step=index,plan=int(r.get('plannerSeconds')is not None and not slot.get('urgent')),
    drop_available=offered('丢弃 '),selected=name if taken else '',amount=amt,matched=int(match),
    later_delta=later,free=at('inventoryFree'),next_free=next_free,next_free_change=renew,next_pre_delta=next_pre_delta,
    reviewed=(slot.get("policyStats")or{}).get("review"),largest_stack_count=max(counts.values(),default=0),
    raw_iron=sum(n for k,n in current if k=='raw_iron'),ingots=sum(n for k,n in current if k=='iron_ingot'),
    ore_offer=max(offered('采集 '+k)for k in ('iron_ore','deepslate_iron_ore')),
    bench_offer=offered('放置 crafting_table'),pick_offer=offered('合成 stone_pickaxe'),
    iron_offer=max(offered('合成 iron_'+k) for k in ('helmet','chestplate','boots','leggings')),
    iron_gear=sum(n for k,n in current if k in ('iron_chestplate','iron_helmet','iron_boots','iron_leggings')),
    iron_worn=sum(k in ('iron_chestplate','iron_helmet','iron_boots','iron_leggings')for k in gear),
    iron_crafted=int(route.get('kind')=='craft' and name in ('iron_chestplate','iron_helmet','iron_boots','iron_leggings')and delta.get(name,0)>0),
    q_packet=int(any(str(x).lower()in ('q','keyq')for a in (at('packets',{})or{}).get('keys',[])for x in a)),
    policy=(slot.get('policyStats')or{}).get('presentation'),tokens=(slot.get('policyStats')or{}).get('tokens')))
 with (out/'inventory.csv').open('w',newline='')as f:
  w=csv.DictWriter(f,fieldnames=rows[0],lineterminator='\n');w.writeheader();w.writerows(rows)
def summary(out):
 with (out/'inventory.csv').open()as f:rows=list(csv.DictReader(f))
 def qty(r,k):return int(r[k]or 0)
 for i,r in enumerate(rows,1):
  assert int(r['step'])==i
  assert not qty(r,'matched') or qty(r,'amount')>0
 if (out/'steps.csv').exists():
  with (out/'steps.csv').open()as f:
   turns=list(csv.DictReader(f));assert len(rows)==len(turns)
   for r,t in zip(rows,turns):
    assert r['free']==t['free'] and r['plan']==t['planned']
    assert bool(r['selected'])==(t['action']=='discard')
 discards=[r for r in rows if r['selected']]
 return dict(steps=len(rows),plan_count=sum(qty(r,'plan')for r in rows),
  visible={k:sum(qty(r,k) for r in rows if qty(r,'plan'))for k in ('drop_available','ore_offer','pick_offer','bench_offer','iron_offer')},
  peak={k:max(qty(r,k)for r in rows)for k in ('raw_iron','ingots','iron_gear','iron_worn','tokens','largest_stack_count')},
  policies=dict(Counter(r['policy']or 'other' for r in rows if qty(r,'plan'))),
  crafted=sum(qty(r,'iron_crafted')for r in rows),q_packets=sum(qty(r,'q_packet')for r in rows),
  discards=len(discards),matches=sum(qty(r,'matched')for r in discards),
  reviewed=sum(bool(r['reviewed'])for r in rows),
  full_steps=sum(r['free']=='0'for r in rows),
  full_drops=sum(r['free']=='0'for r in discards),
  full_to_open=sum(r['free']=='0'and qty(r,'next_free')>0 for r in discards),
  full_still_full=sum(r['free']=='0'and r['next_free']=='0' for r in discards),
  retained_decrease=sum(qty(r,'matched') and qty(r,'next_pre_delta')<0 for r in discards),
  requests=[{k:r[k]for k in ['step','selected','amount','matched','later_delta','free','next_free','next_pre_delta']}for r in discards])
if __name__=='__main__':
 path=Path(sys.argv[1])
 if len(sys.argv)>2:export(path,int(sys.argv[2]))
 print(json.dumps(summary(path),indent=2,sort_keys=True,allow_nan=False))
