"""Read-only, single-frame Action44 comparison. No game input."""
from pathlib import Path
import math,csv,random,statistics,time,hashlib
import team_runtime,team_vision,models,strategy55
from track import read

def variants(state,prior):
    risk=state['safety']
    bearing=risk.get('enemyDirection') or '不明'
    distances=' '.join(f'{k}{d:+.1f}' for k,d in risk['enemyRangeDelta'].items())
    return {
        'H':strategy55.actor_brief(state,prior,'A'),
        'concise':f'自己选择 WASD 移动方向，按住跑向空地，远离{bearing}方的危险。',
        'bindings':f'威胁来自{bearing}方。W前进 A左移 S后退 D右移。按住合适的移动键通过空地，甩开敌人。',
        'projection':f'各方向一步后的敌距变化 {distances}，正数表示拉远。看画面选通路，持续按住 WASD 移动键逃离。'
    }

def metrics(pkt,risk):
    # Compare against the pre-existing single-axis displacement estimates only.
    axis={'w':'前','a':'左','s':'后','d':'右'}
    pressed={k for group in pkt.get('keys',[]) for k in group}
    walking=pressed&set(axis)
    predicted=None
    if len(walking)==1 and not pkt.get('dx'):
        predicted=risk['enemyRangeDelta'].get(axis[next(iter(walking))])
    return dict(valid=int(bool(pkt)),motion=int(bool(walking)),arrow=int(any(k.startswith('Arrow')for k in pressed)),
                still=int(not pressed and not any(pkt.get(k) for k in ('dx','dy','wheel'))),range_delta=predicted)

def compare(limit=20):
    data=read()
    paths=[]; used=set()
    for path in sorted(Path('contacts').glob('*.png')):
        t=int(path.stem)/1000
        j=min(range(len(data)),key=lambda j:abs(data[j]['time']-t))
        lag=abs(data[j]['time']-t)
        risk=data[j]['safety']['A']
        if lag>.1 or not risk.get('enemyRangeDelta'):continue
        fingerprint=hashlib.sha256(path.read_bytes()).digest()
        if fingerprint in used:continue
        used.add(fingerprint)
        paths.append((path,j,round(lag,3)))
    print('matched',len(paths),flush=True)
    assert team_runtime.action44_enabled()
    port=team_runtime.BASE
    endpoint=f'http://127.0.0.1:{port}/act'
    answers=Path('contact_pairs.csv')
    keys=['frame','sample','delay','range_before','valid','motion','arrow','still','range_delta','seconds']
    seen=set()
    if answers.exists():
        with answers.open() as f:
            seen={(int(x['frame']),x['sample']) for x in csv.DictReader(f)}
    with answers.open('a') as f:
        out=csv.DictWriter(f,keys,lineterminator='\n')
        if not seen:out.writeheader()
        for i,(path,j,lag) in enumerate(paths[:limit]):
            r=data[j]
            risk=r['safety']['A']
            state={'health':r['health']['A'],'safety':risk}
            options=variants(state,data[j:j+1])
            order=list(options)
            random.Random(i).shuffle(order)
            for tag in order:
                if (i,tag) in seen:continue
                if team_runtime.listener(port) is None:
                    print('worker restarting')
                    return
                before=time.monotonic()
                result=models.decide_mlx([str(path.resolve())],options[tag],endpoint=endpoint,mode='Action44',timeout=12)
                elapsed=round(time.monotonic()-before,3)
                pkt=team_vision.packet(result.get('action')) or {}
                out.writerow(dict(frame=i,sample=tag,delay=lag,range_before=risk.get('enemyDistance'),
                                seconds=elapsed,**metrics(pkt,risk)))
                f.flush()
                time.sleep(.65)

def report():
    with Path('contact_pairs.csv').open() as f:
        data=list(csv.DictReader(f))
    for label in sorted({x['sample'] for x in data}):
        rows=[x for x in data if x['sample']==label]
        vals=[float(x['range_delta']) for x in rows if x['range_delta']]
        print(label,len(rows),{k:sum(int(r[k]) for r in rows) for k in ('valid','still','motion','arrow')},
              'comparable',len(vals),'positive',sum(v>0 for v in vals),'negative',sum(v<0 for v in vals))
if __name__=='__main__':
    import sys
    if 'stats' not in sys.argv:compare()
    report()
