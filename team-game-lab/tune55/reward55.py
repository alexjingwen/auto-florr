"""Offline-only audit of candidate rewards on equal wall-time windows.

Read anonymized records from score55/extract55. No policy, weight updates,
controller calls or inferred alternatives. Parameter choices are experimental.
"""
import csv
import json
import sys
from pathlib import Path
from score55 import read

def potential(stock, scale=64):
    if stock<0 or scale<=0:
        raise ValueError('invalid stock or scale')
    return stock/(scale+stock)

def invalid_attempt(row):
    # A missing receipt alone is not an idle. A path can move before timeout.
    return (row['action']!='wait' and row['input']==0 and row['error']==0
            and row['receipt']!='respawn' and row['move'] is not None
            and row['move']<.1 and row['gain']==0 and row['spent']==0
            and (row['empty_packet'] or row['receipt'] in
                 {'out_of_reach','search_timeout','action_timeout','not_visible','no_path'}))

def credit(rows,deaths,seconds,scale=64):
    """Score only the selected segment, never bootstrap through an offline gap."""
    start=rows[0]['wood_before']
    end=rows[-1]['wood_after']
    elapsed=0.
    for a,b in zip(rows,rows[1:]):
        if (a['action']==b['action'] and invalid_attempt(a) and invalid_attempt(b)):
            elapsed+=b['seconds']-a['seconds']
    penalty=min(1.,elapsed/seconds)
    close=[r for r in rows if r['enemy_after'] is not None and r['enemy_after']<=3]
    # Require two distinct time-separated readings, and no death or respawn.
    clear=False
    if close and not deaths and all(r['receipt']!='respawn' for r in rows):
        later=[r for r in rows if r['seconds']>=close[-1]['seconds']+3]
        clear=bool(len(later)>=2 and later[-1]['seconds']-later[-2]['seconds']>=.5
                   and all(x['enemy_after'] is None or x['enemy_after']>=6 for x in later[-2:]))
    stock_diff=potential(end,scale)-potential(start,scale)
    score=-deaths+.25*stock_diff+.25*int(clear)-.125*penalty
    return dict(steps=len(rows),deaths=deaths,inputs=sum(r['input']for r in rows),
                positive_gain=sum(r['gain'] for r in rows),net=end-start,
                clear=int(clear),repeat_s=round(elapsed,3),reward=round(score,7))

def audit(base,seconds=30):
    steps=read(base/'steps.csv')
    events=read(base/'events.csv')
    marks=read(base/'boundaries.csv')
    result=[]
    for i,(left,right) in enumerate(zip(marks,marks[1:])):
        start=left['seconds']
        while start+seconds<=right['seconds']:
            end=start+seconds
            rows=[r for r in steps if start<=r['seconds']<end]
            logins=[e for e in events if e['event'] in ('join','leave') and e['seconds']<end]
            outage=bool(logins and (logins[-1]['seconds']>=start or logins[-1]['event']=='leave'))
            deaths=sum(e['event']=='death' and start<=e['seconds']<end for e in events)
            reason=('connection' if outage else 'missing' if not rows or rows[0]['wood_before'] is None
                    else 'observation_gap' if rows[0]['seconds']-start>15 or end-rows[-1]['seconds']>15
                    else 'boundary_respawn' if any(r['receipt']=='respawn' for r in rows) and not deaths
                    else '')
            item=dict(cycle=i//2+1,phase=left['phase'],start=round(start,3),excluded=reason)
            if not reason:
                item.update(credit(rows,deaths,seconds))
            result.append(item)
            start=end
    return result

def summarize(windows):
    samples=[x for x in windows if not x['excluded']]
    dying=[x for x in samples if x['deaths']]
    return dict(windows=len(windows),scored=len(samples),excluded=len(windows)-len(samples),
        fatal=len(dying),fatal_with_input=sum(r['inputs']>0 for r in dying),
        fatal_positive_reward=sum(r['reward']>0 for r in dying),
        no_death_with_gain=sum(r['net']>0 and not r['deaths'] for r in samples),
        gross_positive_net_nonpositive=sum(r['positive_gain']>0 and r['net']<=0 for r in samples),
        possible_clear=sum(r['clear']for r in samples),repeat_windows=sum(r['repeat_s']>0 for r in samples),
        no_credit_for_quiet=sum(r['reward']==0 and not r['deaths'] and not r['net'] for r in samples))

def run(base):
    windows=audit(base)
    fields=['cycle','phase','start','excluded','steps','deaths','inputs','positive_gain','net','clear','repeat_s','reward']
    with (base/'windows.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=fields,lineterminator='\n')
        writer.writeheader()
        writer.writerows(windows)
    report={k:summarize(z) for k,z in [('all',windows),('cycles_1_3',[w for w in windows if w['cycle']<=3]),
                                         ('cycle_4',[w for w in windows if w['cycle']==4])]}
    (base/'reward_audit.json').write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
    print(report['all'])
if __name__=='__main__':
    run(Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).parent/'results')
