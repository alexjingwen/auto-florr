"""Re-score the same frozen rollouts. No item labels, policy inputs or execution effects."""
from reward57 import clip,components as original
def logistics(rows):
 failed=unneeded=0
 for i,p in enumerate(rows):
  if p['kind']!='discard' or p.get('urgent') or p.get('deaths'):continue
  start=p['start'].get('free')
  after=p['end'].get('free')
  next_frame=rows[i+1]['start'].get('free') if i+1<len(rows) else after
  if None in (start,after,next_frame):continue
  repeated=any(x['kind']=='discard'for x in rows[max(0,i-3):i])
  # A slot filled by a successful pickup is not evidence of idle waste.
  if not p.get('failed_effect') and p.get('unchanged') and next_frame<=start:
   failed+=1
  if repeated and start>0 and all(q['start'].get('free')and q['end'].get('free') for q in rows[i:min(i+3,len(rows))]):
   unneeded+=1
 return round(-min(.32,.055*failed+.045*unneeded),6)
def components(row):
 return dict(original(row),logistics=logistics(row.get('parts')or[row]))
def score(row,scale=1.):
 c=components(row)
 life=c.pop('life')
 c['logistics']*=scale
 return round(life+clip(sum(c.values()),.90),6)
