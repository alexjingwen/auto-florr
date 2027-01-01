"""A net target-item gain during a distant attempt can be coincidental.
Separate strict receipts, delayed receipts, near misses, and repeated attempts."""
import csv,sys,json
from collections import Counter
from pathlib import Path
def evaluate(src):
 with (src/'steps.csv').open()as f:rows=list(csv.DictReader(f))
 n=Counter();prev=None;far=[];fail=Counter();swaps=Counter();first={}
 for r in rows:
  d=r.get('chosen_m');key=r.get('selected');ok=r.get('ok')=='1'
  n['steps']+=1
  if r['input']=='0':n['no_input_'+r['action']]+=1
  if r['action']=='craft'and int(r['product_delta']or'0')>0:
   swaps[r['item']]+=int(r['product_delta'])
  if not d or not key:
   prev=None
   continue
  step=int(r['step'])
  receipt=r['receipt']
  gain=int(r['matched']or 0)>0 and int(r['gain']or 0)>0
  confirmed=gain and ok and receipt=='wood_collected'
  d=float(d)
  if d>=10:
   n['far']+=1
   first.setdefault(key,step)
   n['same_target_consecutive']+=int(prev==key)
   if gain:
    far.append({k:r[k]for k in ('step','item','chosen_m','matched','wood_before','wood_after','ok','receipt')})
   if confirmed:n['strict']+=1
   if gain:n['same_type_gain']+=1
   if not confirmed:fail[receipt]+=1
   prev=key
  else:
   if confirmed and key in first:
    n['later_strict']+=1
    del first[key]
   prev=None
 for k in ['strict','later_strict','same_type_gain','same_target_consecutive','far']:n[k]+=0
 return dict(counts=n,nonconfirmed=fail,increases=far,products=swaps)
if __name__=="__main__":print(json.dumps(evaluate(Path(sys.argv[1])),indent=2,sort_keys=True))
