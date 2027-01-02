"""Audit segmentation readiness from event order, without changing gameplay."""
from events62 import events,runname
from collections import Counter
import json
def evidence(name,limit=None):
 out=Counter();idx=0;last=None
 windows=[]
 for x,d in events(name,('scene.result','scene.reuse','observation','state.read','plan.observation','planning.start','qwen.request')):
  if limit and x['seq']>limit:break
  event=x['event']
  if event=='observation' and d['image']!=last:
   if windows:windows[-1]['end']=x['ts']
   last=d['image'];windows.append(dict(image=last,plan=[],mask=[],snap=[]))
  if event=='scene.result' and (d.get('segment') or {}).get('accepted'):
   out['accepted']+=1
   if not d['fresh']:out['already_obsolete']+=1
   elif not windows or last!=d['image']:out['unpaired']+=1
   else:windows[-1]['mask'].append(x['ts'])
  if event=='state.read' and windows:windows[-1]['snap'].append(x['ts'])
  if event=='qwen.request' and d.get('messages'):
   out['requests']+=1
   if windows:windows[-1]['plan'].append(x['ts'])
   body=json.loads(d['messages'][-1]['content'])['现场']
   if 'SAM2.1' in str(body.get('画面反馈')):out['included']+=1
 for w in windows:
  for t in w['mask']:
   if not w['plan']:out['no_request_before_image_change' if 'end' in w else 'pending']+=1
   elif t>max(w['plan']):out['ready_after_last_request']+=1
   else:out['ready_before_a_request']+=1
 return dict(out)
if __name__=='__main__':
 import sys
 for n in sys.argv[1:] or [runname()]:print(n,evidence(n))
