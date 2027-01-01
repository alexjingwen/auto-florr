from word57 import *
from collections import Counter
import florr_actor,hashlib,sys
def collect(folder):
 cnt=Counter();seen=set()
 for name in ('batch2','batch4','challenge','orbitwide','postwide','studio4','harbor4'):
  root=folder/name
  for r in map(json.loads,(root/'scores.jsonl').read_text().splitlines()):
   good=r.get('hit') and r.get('sent') and r['after']['status']=='success' and r['after']['method']=='click'
   neg=r['negative'] and not r['sent']
   if not (good or neg):continue
   path=root/(r['key']+'.png')
   group=(name,r['game'],bool(good))
   if cnt[group]>=(24 if good else 9) or not path.is_file():continue
   digest=hashlib.sha256(path.read_bytes()).digest()
   if digest in seen:continue
   seen.add(digest)
   raw=cv2.imread(str(path));marked=raw.copy()
   florr_actor.draw_cursor(marked,[r['x'],r['y']])
   t=time.monotonic()
   f=encode(raw,marked,r['goal'])
   label=[r['cmd']['dx']/r['w'],r['cmd']['dy']/r['h'],1]if good else [0,0,0]
   yield dict(game=r['game'],train=name in ('batch2','batch4'),x=f.tolist(),y=label,size=[r['w'],r['h']],ms=round(1000*(time.monotonic()-t),2))
   cnt[group]+=1
  print(name,sum(cnt.values()),flush=True)
def score(rows,params):
 out=Counter()
 for r in rows:
  d,click=forward(params,r['x'])
  if r['y'][2]:
   out['positive']+=1
   out['proposed']+=int(click)
   if click:
    err=np.linalg.norm((d-r['y'][:2])*r['size'])
    for n in (10,20,40):out['within_'+str(n)]+=int(err<=n)
  else:
   out['negative']+=1;out['false_click']+=int(click)
 return out
if __name__=='__main__':
 if len(sys.argv)>1:
  with open('local.jsonl','x')as file:
   for row in collect(Path(sys.argv[1])):print(json.dumps(row),file=file,flush=True)
 rows=list(map(json.loads,open('local.jsonl')))
 train=[r for r in rows if r['train']];test=[r for r in rows if not r['train']]
 params=fit([r['x']for r in train],[r['y']for r in train])
 Path('word57.json').write_text(json.dumps(params,indent=2))
 agg=dict(train=score(train,params),test=score(test,params),latency_ms=np.percentile([r['ms']for r in rows],[50,95]).tolist(),games={g:score([r for r in test if r['game']==g],params) for g in sorted(set(r['game']for r in test))})
 Path('benchmark.json').write_text(json.dumps(agg,indent=2))
 print(agg)
