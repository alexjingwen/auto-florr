"""Private on-host frame comparison, sends inference requests only. No game controls.
Use existing AutoPlay worker and local images, in daylight, one request at a time.
"""
import csv, time, sys, json, statistics, random, os
from pathlib import Path
import models,team_runtime,team_vision,strategy55
from track import read

def compare(limit=12):
    root=Path('frames')
    data=read()
    paths=sorted(root.glob('*.png'))
    if len(paths)>limit:
        paths=[paths[round(i*(len(paths)-1)/(limit-1))] for i in range(limit)]
    assert team_runtime.action44_enabled()
    port=team_runtime.BASE
    endpoint=f'http://127.0.0.1:{port}/act'
    answers=Path('paired.csv')
    keys=['frame','sample','threat','delay','valid','empty','motion','look','other','seconds']
    seen=set()
    if answers.exists():
        with answers.open() as f:
            seen={(int(x['frame']),x['sample']) for x in csv.DictReader(f)}
    with answers.open('a') as f:
        out=csv.DictWriter(f,keys,lineterminator='\n')
        if not seen:out.writeheader()
        for i,path in enumerate(paths):
            t=int(path.stem)/1000
            j=min(range(len(data)),key=lambda j:abs(data[j]['time']-t))
            row=data[j]
            lag=round(abs(row['time']-t),2)
            state={'health':row['health']['A'],'safety':row['safety']['A']}
            goal='选择开阔处脱离受限位置'
            brief=strategy55.actor_brief(state,data[max(0,j-1):j],'A',goal)
            # The deployed release uses H, whilst the original experiment ran on J.
            prompts={
                'H':brief,
                'J':brief.replace('看新画面选退路，受阻或挨打就换路线。自己选 WASD 移动键持续按住跑开。',
                                  '看新画面选通路，受阻或挨打就换路线并脱险。自己选 WASD 移动键持续按住移动。'),
                'short':'自己选择 WASD 移动方向，按住跑向空地，远离危险。',
                'plain':'持续移动，在画面中寻找可以通过的路线。'}
            order=['J','H','short','plain']
            random.Random(i).shuffle(order)
            for tag in order:
                if (i,tag) in seen:continue
                if team_runtime.listener(port) is None:
                    print('worker restarting')
                    return
                before=time.monotonic()
                result=models.decide_mlx([str(path.resolve())],prompts[tag],endpoint=endpoint,mode='Action44',timeout=12)
                elapsed=round(time.monotonic()-before,3)
                packet=team_vision.packet(result.get('action')) or {}
                pressed=set(k for frame in packet.get('keys',[]) for k in frame)
                look=bool(packet.get('dx') or packet.get('dy') or packet.get('wheel'))
                out.writerow(dict(frame=i,sample=tag,threat=int(bool(state['safety'].get('enemy'))),delay=lag,
                    valid=int(bool(packet)),empty=int(bool(packet) and not pressed and not look),
                    motion=int(bool(pressed&set('wasd'))),look=int(look),
                    other=int(bool(pressed-set('wasd'))),seconds=elapsed))
                f.flush()
                time.sleep(.65)

def results():
    with Path('paired.csv').open() as f:
        data=list(csv.DictReader(f))
    for tag in sorted({x['sample'] for x in data}):
        rows=[x for x in data if x['sample']==tag]
        print(tag,len(rows),{k:sum(int(r[k]) for r in rows) for k in ('valid','empty','motion','look','other')},
               'median',round(statistics.median(float(x['seconds']) for x in rows),3))
if __name__=='__main__':
    if 'stats' not in sys.argv:compare()
    results()
