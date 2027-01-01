"""Small bounded heartbeat and resource monitor. Never modifies an action or a world."""
import json,sys,time,os
from pathlib import Path
from collections import Counter
import score58 as s
def last(f,n=1):
 if not f.exists():return []
 with f.open('rb') as r:
  r.seek(max(0,os.fstat(r.fileno()).st_size-160000))
  lines=r.read().splitlines()[-n:]
  return [json.loads(x)for x in lines if x.startswith(b'{')and x.endswith(b'}')]
def show(d):
 rows=s.load(d,'turn')
 made=Counter(x['name'] for x in rows if s.made(x) and (s.equipment(x['name'])or 'furnace' in x['name']))
 gained=Counter()
 for x in rows:
  if x['kind']=='gather'and s.ran(x)and not x['dead']:
   for k,v in x['delta'].items():
    if v>0 and ('iron'in k or k in ('cobblestone','cobbled_deepslate','coal')):gained[k]+=v
 print(d.name,'N',len(rows),'think',sum(x['meta']['think']for x in rows),'issued',sum(s.ran(x)for x in rows),'P50/95',s.pct(x['meta']['ms']/1000 for x in rows if x['valid']),'wood',sum(s.received(x)for x in rows),'ore',dict(gained),'gear',dict(made),'deaths',rows[-1]['after']['life']if rows else None,'held',sorted(set(x['after']['held']for x in rows if s.equipment(x['after']['held']))),'armor',max([len(x['after']['gear'])for x in rows]or[0]))
 print('resource',last(d/'resource.jsonl'),'elapsed',last(d/'clock.jsonl'),'done',(d/'done.json').exists())
def watch(name,until,limit):
 d=Path('runs')/name
 start=time.monotonic()
 while True:
  c=last(d/'clock.jsonl');m=last(d/'resource.jsonl');rows=last(d/'turn.jsonl',5)
  if (d/'done.json').exists() or Path('exit59').exists():break
  if time.monotonic()-start>=limit:break
  if c and (c[0]['span']>=until or time.time()-(d/'clock.jsonl').stat().st_mtime>150):break
  if m and (m[0]['pressure']>1 or m[0]['swap']>=15000 or m[0]['disk']<50):break
  if len(rows)>=4 and all(x['meta'].get('error')for x in rows[-3:]):break
  if not c and time.monotonic()-start>160:break
  time.sleep(8)
 show(d)
if __name__=='__main__':watch(sys.argv[1],int(sys.argv[2]),int(sys.argv[3]))
