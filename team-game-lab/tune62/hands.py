"""Replay only. Never imports game control. Match public text to the request it answered."""
from collections import Counter
import json

def summarize(stream):
    totals=Counter(); first=[]; recent=[]
    current=None
    for row,d in stream:
        if row['event']=='qwen.request':
            if not d.get('messages'):continue
            if current is not None:raise ValueError('Overlapping planning requests are ambiguous')
            body=json.loads(d['messages'][-1]['content'])
            current=(row['seq'],body['现场'],body['选项'])
            continue
        if row['event']=='qwen.error':
            if not d.get('request'):current=None; totals['errors']+=1
            continue
        if row['event']!='qwen.public' or 'content' not in d:continue
        if current is None:raise ValueError('Unpaired planner response')
        seq,state,options=current
        current=None
        totals['answered']+=1
        held=state.get('手持')
        if not (state.get('持有') or {}).get('stone_pickaxe') or held in ('stone_pickaxe',None,'未知'):continue
        totals['stored_not_held']+=1
        if '手持 stone_pickaxe' not in options.values():continue
        totals['equip_available']+=1
        try:response=json.loads(d['content'])
        except (TypeError,ValueError):
            totals['invalid']+=1;continue
        if not isinstance(response,dict):totals['invalid']+=1;continue
        totals['eligible']+=1
        text=(response.get('plan') or '').strip()
        label=options.get(str(response.get('choice')),'')
        equips=label=='手持 stone_pickaxe'
        totals['equip_selected']+=int(equips)
        if not text.startswith('石镐已在手'):continue
        totals['explicit_claim']+=1
        totals['claim_and_equips']+=int(equips)
        totals['claim_and_clear']+=int(label.startswith('清障'))
        if len(first)<3:first.append(seq)
        recent=(recent+[seq])[-3:]
    return dict(counts=dict(totals),first_claims=first,last_claims=recent,pending=int(current is not None))

def audit(name,stop=None):
    from events62 import events
    def stream():
        for r,v in events(name,('qwen.request','qwen.public','qwen.error')):
            if stop and r['seq']>stop:break
            yield r,v
    return summarize(stream())

if __name__=='__main__':
    import sys
    print(audit(sys.argv[1],int(sys.argv[2]) if len(sys.argv)>2 else None))
