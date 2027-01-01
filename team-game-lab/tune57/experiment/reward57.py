"""Trajectory utility. All game semantics are measurements, never sent to the policy."""
from collections import Counter
import math
# Local benchmark rubric for comparing equipment in the same slot.
# Quality is ordinal, not attack damage. Gold tools do not unlock stone-tier mining.
TOOLS={'pickaxe','axe','sword','shovel','hoe','spear'}
ARMOR={'helmet','chestplate','leggings','boots'}
TOOL_Q={'wooden':1,'golden':1,'stone':2,'copper':2,'iron':3,'diamond':4,'netherite':5}
ARMOR_Q={'leather':1,'golden':1,'chainmail':2,'copper':2,'iron':3,'diamond':4,'netherite':5}
def clip(x,b=1):return min(b,max(-b,x))
def quality(name):
 if name=='shield':return 'shield',2
 material,_,slot=name.rpartition('_')
 q=TOOL_Q if slot in TOOLS else ARMOR_Q if slot in ARMOR else {}
 return (slot,q[material]) if material in q else ('',0)
def metrics(items,gear):
 best={};worn={}
 for item in [k for k,n in items.items() if n>0]+list(gear.values()):
  key,q=quality(item)
  if q:best[key]=max(best.get(key,0),q)
 for name in gear.values():
  slot,q=quality(name)
  if q and (slot in ARMOR or slot=='shield'):worn[slot]=max(q,worn.get(slot,0))
 return dict(best=best,worn=worn,raw=items.get('raw_iron',0),ingot=items.get('iron_ingot',0),diamond=items.get('diamond',0))
def potential(m):
 # Value unique capabilities, actual wear and useful resources. Re-equipping and
 # duplicate tools cannot increase this potential.
 q=sum((.18 if k=="pickaxe" else .24 if k in ARMOR else .085)*v for k,v in m['best'].items())
 wear=.07*sum(m['worn'].values())
 return q+wear+.045*math.sqrt(min(8,m["raw"]))+.075*math.sqrt(min(8,m["ingot"]))+.10*math.sqrt(min(5,m["diamond"]))
def components(row):
 parts=row.get('parts') or [row]
 a,b=parts[0]['start'],parts[-1]['end']
 deaths=sum(p['deaths'] for p in parts)
 assert deaths==row['deaths']
 failures=duplicates=stuck=0
 seen=set();far=set();later=set()
 for p in parts:
  target=p.get('target')
  if target and p.get('far'):seen.add(target)
  if target and target in seen and p.get('matched',0)>0 and p['gain']>0 and not p['deaths']:
   if p.get('far'):far.add(target)
   elif target not in far:later.add(target)
  if p['kind']=='craft' and p['ok'] and p.get('product_gain',0)>0:
   slot,q=quality(p.get('item',''))
   if q and p['start']['caps']['best'].get(slot,0)>=q:duplicates+=1
  if p['stagnant'] or p.get('failed_effect'):failures+=1
  if p['kind']=='wait' and p.get('unchanged'):stuck+=1
 # Use endpoints across the full sequence. Repeating a conversion or a pickup
 # cycle cannot mint item progress. Material costs are discounted only on
 # confirmed recipes whose output increased.
 conversion=sum(max(0,-p['gain']) for p in parts if p['kind']=='craft' and p['ok'] and p.get('product_gain',0)>0)
 net=b['wood']-a['wood']
 retained=.16*clip(net,3) + .125*min(conversion,max(0,-net),3)
 distance=.28*min(2,len(far))+.15*min(2,len(later-far))
 hp=0 if deaths else .30*(b['hp']-a['hp'])/20
 escape=.10*int(not deaths and any(p['clear']for p in parts) and (b['distance'] is None or b['distance']>=6))
 equip=clip(potential(b['caps'])-potential(a['caps']),.75)
 costs=-.065*min(failures,5)-.10*min(duplicates,3)-.045*max(0,stuck-1)
 return dict(life=-deaths,health=hp,escape=escape,equipment=round(equip,6),wood=round(retained,6),remote=round(distance,6),waste=round(costs,6))
def score(row):
 c=components(row)
 life=c.pop('life')
 return round(life+clip(sum(c.values()),.90),6)
