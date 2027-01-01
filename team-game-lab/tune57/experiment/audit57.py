"""Recompute the anonymized MC trajectory returns using only public measurements."""
import sys,json,collections,math
from pathlib import Path
from logistics57 import components,score
def export(folder,output):
 from train57 import read
 groups=[]
 for f in sorted(folder.glob('*.npz')):
  episode=read(f);m=episode['meta']
  names={};trajectories=[]
  for arm,r in enumerate(m['results']):
   parts=[]
   for cmd,p in zip(episode['labels'][arm].split(' → '),r['parts'],strict=True):
    take={k:p[k] for k in ('kind','item','gain','matched','ok','deaths','far','confirmed','close','clear','move','stagnant','unchanged','failed_effect','span','dist','urgent','actions','product_gain') if k in p}
    if p.get('target'):take['target']=names.setdefault(p['target'],len(names)+1)
    take.update(command=cmd)
    for k in ['start','end']:
     take[k]={q:p[k][q]for q in ['hp','food','wood','caps','free','distance']}
    parts.append(take)
   trajectories.append(dict(parts=parts,deaths=r['deaths'],sample_score=r['sample_score'],score=r['score'],components=r['components']))
  groups.append(dict(key=m['key'],state=m['digest'],split=episode['split'],night=m['night'],temp=episode['temp'],traces=trajectories))
 output.write_text(json.dumps(groups,ensure_ascii=False,indent=2,allow_nan=False))
def audit(groups):
 seen={};names=set();n=collections.Counter();gains=collections.Counter();items=collections.Counter()
 for g in groups:
  assert g['key'] not in names; names.add(g['key'])
  assert seen.setdefault(g['state'],g['split'])==g['split']
  a=g['traces']
  assert len(a)==4 and all(t['parts'][0]['start']==a[0]['parts'][0]['start']for t in a)
  n['groups']+=1;n['night_groups']+=g['night'];n[g['split']]+=1
  n['distinct_first']+=len({t['parts'][0]['command']for t in a})>1
  n['distinct_plans']+=len({tuple(p['command']for p in t['parts'])for t in a})>1
  n['distinct_rewards']+=len({t['score']for t in a})>1
  for t in a:
   assert len(t['parts'])==8
   assert math.isclose(score(t),t['score'],abs_tol=1e-6)
   assert score(t,0)==t['sample_score']
   n['logistics_penalty']+=t['score']<t['sample_score']
   assert components(t)==t['components']
   if t['deaths']:assert t['score']<0
   n['deaths']+=t['deaths'];n['trajectories']+=1
   n['gear_up']+=t['components']['equipment']>0
   n['gear_down']+=t['components']['equipment']<0
   n['positive_return']+=t['score']>0
   for p in t['parts']:
    assert p['gain']==p['end']['wood']-p['start']['wood']
    assert not p['confirmed'] or p['far'] and p['gain']>0 and p['matched']>0
    assert not p['far'] or p['kind']=='gather' and p['dist']>=10
    if p['kind']=='discard':
     n['discards']+=1
     n['discard_had_room']+=p['start']['free']>0
     n['discard_opened']+=p['end']['free']>p['start']['free']
    n['steps']+=1;n['far']+=p['far'];n['confirmed']+=p['confirmed']
    n['approach']+=p['close'];n['escaped']+=p['clear']
    if p['kind']=='craft':
     if p['ok']:assert p['product_gain']>0
     n['crafted']+=p['ok'];n['craft']+=1
     if p['ok']:items[p['item']]+=1
    n['raw_iron_increase']+=p['end']['caps']['raw']>p['start']['caps']['raw']
    n['ingot_increase']+=p['end']['caps']['ingot']>p['start']['caps']['ingot']
    n['iron_worn']+=any(v==3 and k!='shield' for k,v in p['end']['caps']['worn'].items())
    if p['confirmed']:gains[str(p['dist'])]+=1
 n['unique_states']=len(seen)
 return dict(totals=dict(n),crafts=dict(items),distances=dict(gains))
if __name__=='__main__':
 path=Path(sys.argv[1])
 if len(sys.argv)>2: export(Path(sys.argv[2]),path)
 print(json.dumps(audit(json.loads(path.read_text())),sort_keys=True,indent=2,ensure_ascii=False))
