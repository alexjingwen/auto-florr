"""Re-evaluate every complete cached command under the three Qwen4 output heads. No sampling."""
import json,sys,collections,math
from pathlib import Path
from train57 import read
from policy56 import load,distribution
def audit():
 d=json.loads(Path('duel/deck.json').read_text())
 deck={x['id'].rsplit('-',1)[0]:x for x in d if x['order']==0}
 out={}
 for name,adapter in [('base',None),('parent','parent/adapter.npz'),('trained','round5/adapter.npz')]:
  model=load('.',adapter)
  report={};positions={}
  for k,o in deck.items():
   e=read(Path('aux')/(k+'.npz'));meta=e['meta']
   group='other' if o['game']!='minecraft' else ('mc_challenge'if o['split']=='challenge'else 'real_mc')
   assert set(meta['paths'])==set(o['choices'])
   p=[distribution(model[0],h,ids,model[1],e['temp'])for h,ids,_ in e['nodes']]
   options=[s for s,path in meta['paths'].items()if all(p[int(i)].argmax()==a for i,a in path.items())]
   assert len(options)==1
   label=options[0];j=o['choices'].index(label)
   assert meta['grades'][label]==o['grades'][j]
   grade=o['grades'][j];positions[o['id']]=j
   for family in ['all',group]:
    c=report.setdefault(family,collections.Counter())
    c.update(n=1,correct=int(grade[0]==1),points=grade[0],risk=grade[1])
  out[name]=dict(report=report,positions=positions)
  del model
 return out
if __name__=="__main__":print(json.dumps(audit(),ensure_ascii=False,indent=2))
