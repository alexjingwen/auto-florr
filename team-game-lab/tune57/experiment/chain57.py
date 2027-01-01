"""Measure observability of upgrade and logistics transitions without touching game policy."""
from collections import Counter
import json,re,sys,math
from pathlib import Path
import track
from reward57 import quality
def diagnose(rows):
 available=Counter();chosen=Counter();receipts=Counter();transition=Counter()
 def note(bucket,key):
  if key:bucket[key]+=1
 def group(kind,name):
  slot,tier=quality(name)
  if name.endswith('_ore') or slot or name in ('stone','cobblestone','coal','crafting_table','furnace','raw_iron','iron_ingot','stick'):
   return kind+' '+name
 for i,r in enumerate(rows):
  actor=r['roles']['A'];route=actor.get('route')or{}
  if r.get('plannerSeconds')is None or actor.get('urgent'):continue
  options=(r.get('available')or{}).get('A',[])
  labels=set()
  for opt in options:
   m=re.match(r'(\S+) ([a-z_]+)',opt)
   if m:
    tag=group(*m.groups())
    if tag:labels.add(tag)
  available.update(labels)
  name=route.get('name')or''
  meta=(r.get('results')or{}).get('A',{})or{}
  delta=meta.get('delta')or{}
  kind=route.get('kind')or ''
  key=group(kind,name)
  if kind=='discard':
   if name.endswith(('_log','_stem')):transition['log_drop']+=1
   if quality(name)[1]:transition['equipment_drop']+=1
   if name in ('crafting_table','furnace'):transition['facility_drop']+=1
  if kind=='gather':
   if delta.get(name,0)>0:transition['same_item_gain']+=1
   if name=='stone':
    if delta.get('cobblestone',0)>0:transition['stone_to_cobble']+=1
  note(chosen,key)
  if (kind=='craft' and delta.get(name,0)>0) or (kind!='craft' and isinstance(meta.get('status'),dict)and meta['status'].get('ok')):
   note(receipts,key)
  transition['plans']+=1
  stock=(r.get('preInventory')or{}).get('A',{})or{}
  if stock.get('wooden_pickaxe'):transition['has_wooden_pick']+=1
  if stock.get('stone_pickaxe'):transition['has_stone_pick']+=1
  if stock.get('stick',0)>=2 and stock.get('cobblestone',0)>=3:transition['has_pick_materials']+=1
  if stock.get('crafting_table'):transition['has_table_item']+=1
  if any('_ore' in opt and opt.startswith('采集 ') for opt in options):transition['can_gather_ore']+=1
  if kind=='discard' and r['inventoryFree']['A']==0 and i+1<len(rows) and rows[i+1]['inventoryFree']['A']>0:
   transition['open_next']+=1
   for b in rows[i+1:i+5]:
    rt=b['roles']['A'].get('route')or{}
    if rt.get('kind')=='gather' and rt.get('name','').endswith(('_log','_stem')) and ((b['results']['A']or{}).get('delta')or{}).get(rt['name'],0)>0:
     transition['open_then_log_next_four']+=1;break
 return dict(available=available,selected=chosen,receipt=receipts,conditions=transition)
if __name__=="__main__":
 rr=track.read();a=track.boundaries(rr)
 print(json.dumps(diagnose(rr[a[0]:a[int(sys.argv[1])]]),ensure_ascii=False,indent=2,sort_keys=True))
