"""Report only committed endpoints, grouped by life. No application imports or inputs."""
from collections import deque
from pathlib import Path
from math import hypot
import json
def episodes(rows):
    ret=[]
    life=-1
    for a in rows:
        s=a['after']
        pos=s['pos']
        t=a['end']
        if s['life']!=life:
            life=s['life']
            origin=pos
            r=dict(life=life,first_turn=a['i'],start=t,wet_turns=0,max_horizontal=0,urgent=0,urgent_zero=0,inputs=0,input_errors=0,
                   highest_stock={},gear_seen=[],oxygen_initial=s['oxygen'],harvested={},stationary={})
            ret.append(r)
            q=deque()
            bounds=[(deque(),deque()) for k in 'xyz']
        r['last_turn']=a['i']
        r['end']=t
        if isinstance(a['inputs'],int):r['inputs']+=a['inputs']
        else:r['input_errors']+=1
        r['max_horizontal']=max(r['max_horizontal'],round(hypot(origin['x']-pos['x'],origin['z']-pos['z']),2))
        if a.get('urgent'):
            r['urgent']+=1
            if not a['inputs']:r['urgent_zero']+=1
        if s['wet']:r['wet_turns']+=1
        for item,qty in s['stock'].items():
            if item.startswith(('raw_iron','iron_','stone_pickaxe')):
                r['highest_stock'][item]=max(r['highest_stock'].get(item,0),qty)
        if s['gear'] and s['gear'] not in r['gear_seen']:r['gear_seen'].append(s['gear'])
        if a['kind'] in ('gather','clear') and a.get('ok'):
            for item,qty in (a.get('delta') or {}).items():
                if qty>0:r['harvested'][item]=r['harvested'].get(item,0)+qty
        # A span of closely spaced endpoints, not proof of continuous immobility.
        if q and (t-q[-1][0]>2 or s['stock']!=prev['stock'] or s['gear']!=prev['gear'] or
                  s['held']!=prev['held'] or (s['oxygen'] or 0)>max(prev['oxygen'] or 0,0)):
            q.clear()
            for lo,hi in bounds:lo.clear();hi.clear()
        prev=s
        q.append((t,a['i'],r['inputs']))
        for k,(lo,hi) in zip('xyz',bounds):
            v=pos[k]
            while lo and lo[-1][0]>=v:lo.pop()
            while hi and hi[-1][0]<=v:hi.pop()
            lo.append((v,a['i']));hi.append((v,a['i']))
        while any(hi[0][0]-lo[0][0]>=.5 for lo,hi in bounds):
            _,i,_=q.popleft()
            for lo,hi in bounds:
                if lo[0][1]==i:lo.popleft()
                if hi[0][1]==i:hi.popleft()
        dt=round(t-q[0][0],2)
        if dt>r['stationary'].get('seconds',0):
            r['stationary']=dict(seconds=dt,start_turn=q[0][1],end_turn=a['i'],inputs=r['inputs']-q[0][2])
    return ret
def measure(root,count=None):
    def rows():
        with (root/'turn.jsonl').open() as f:
            for line in f:
                if not line.endswith('\n'):break
                d=json.loads(line)
                if count is not None and d['i']>count:break
                yield d
    return episodes(rows())
if __name__=='__main__':
    import sys
    for n in sys.argv[1:]:print(n,json.dumps(measure(Path('runs')/n),ensure_ascii=False))

def categories(stream,episodes):
    """Single-role event stream aligned at committed turns. Ignore pending tail."""
    from collections import Counter
    counts=Counter()
    slices=[(e['stationary'],Counter()) for e in episodes if e.get('stationary')]
    receipt=None
    index=0
    for x,d in stream:
        if x['event']=='receipt':
            assert receipt is None
            receipt=d.get('result') or {}
        if x['event']!='turn':continue
        index+=1
        if index>episodes[-1]['last_turn']:break
        if receipt is None:tag='no_actor_receipt'
        elif receipt.get('ignored') or receipt.get('timedOut'):tag='ignored_or_timeout'
        elif receipt.get('applied'):tag='applied'
        elif receipt.get('held'):tag='held'
        elif receipt.get('released'):tag='release_only'
        elif receipt.get('idle'):tag='idle'
        else:tag='other'
        counts[tag]+=1
        for limits,c in slices:
            if limits['start_turn']<=index<=limits['end_turn']:
                c[tag]+=1
        receipt=None
    for limits,c in slices:limits['receipts']=dict(c)
    assert sum(counts.values())==episodes[-1]['last_turn']
    return dict(counts)
