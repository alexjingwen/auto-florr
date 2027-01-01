"""One GRPO command per trajectory, then observe actual outcomes in replicas.
Every fresh threat retains the production emergency actor. No oracle controls.
"""
from pathlib import Path
import math,sys,os,json,time,traceback,hashlib,copy,random
import numpy as np
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from world56 import World
from records56 import store
sys.path.insert(0,'src')
from check import data
import policy56 as p,team_mc as mc
from compact_act_server import resource_issue
def snap(s):
 r=s['safety']
 return dict(hp=s['health'],food=s['food'],position=s['pos'],inventory=s['inventory'],enemy=r['enemy'],distance=r['enemyDistance'],gear=p.equipment(s),selected=s.get('selected'),night=r['night'],angle=[s.get('yaw'),s.get('pitch')])
def measure(s):
 from reward57 import metrics
 return dict(caps=metrics(mc.stock_counts(s),p.equipment(s)),hp=round(s['health'],3),food=s['food'],enemy=s['safety']['enemy'],distance=s['safety']['enemyDistance'],life=s['life'],free=s.get('capacity',{}).get('free'),wood=sum(n for k,n in s['inventory'] if k.endswith(('_log','_stem'))),gear=p.equipment(s),tier=sum(1 for k,n in s['inventory'] if k.endswith(('_pickaxe','_axe','_boots','_helmet','_chestplate','_leggings')) or k=='shield'),stock=sum(1 for k,n in s['inventory'] if k.startswith(('raw_','iron_ingot','diamond'))))
def compare(w,first):
 s=w.start
 if snap(s)!=snap(first):raise ValueError('initial state diverged')
 if s['safety']['tick']!=first['safety']['tick']:raise ValueError('clock mismatch')
 return True
def run_one(w,label,original,obs,horizon=18):
 s=w.start;bot=w.bot;view=w.view
 r=copy.deepcopy(original)
 if r.get('route'):
  if label not in data(s)[1]:raise ValueError('choice absent on a clone')
  r['route']=data(s)[1][label]
 request=mc.strategy55.delegation(r)
 start=measure(s);target={}
 if 'index' in r.get('route',{}):target=s['options'][r['route']['index']]
 prior=dict(health={'A':s['health']},safety={'A':s['safety']})
 trace=[];actions=0;ok=False;details='';n=0;urgent=0
 w.send('tick unfreeze');t=time.monotonic()
 while True:
  if n==0:active=r
  else:
   local=mc.new_emergency({'A':s},prior)
   if local:active=local['A'];urgent+=1
   elif request and n<request[0] and s['life']==w.start['life']:active=r
   else:active=None
  prior=dict(health={'A':s['health']},safety={'A':s['safety']})
  sent=0
  if active and active['task']!='wait':
   if mc.native_option(active):
    if active['route']['kind']=='secure':result=bot._request({'type':'secure'},timeout=25)
    else:result=mc.verified_interaction(bot,s,active)
    ok=bool(result and result.get('ok'));details=str((result or {}).get('detail')or '')[:150];sent=int(ok)
   else:
    view=bot.render_view(w.dir/'v.png')
    if view['state']['life']==s['life']:
     pred=(mc.visual_walk(view,active) or mc.predict_step('A',view,active,[]))
     action=pred.get('action')
     if action and w.state()['life']==s['life']:
      if active.get('urgent')or active.get('delegated'):action=dict(action,urgent=True)
      try:
       bot.continuous=bool(active.get('urgent') or active.get('delegated'))
       sent=len(bot.apply(action))
      except RuntimeError as err:
       if 'input cancelled' not in str(err):raise
       details='input cancelled'
      finally:bot.continuous=False
    if n==0:ok=bool(sent)
   actions+=sent
  time.sleep(.35 if active else .65)
  s=w.state();elapsed=time.monotonic()-t
  trace.append(dict(t=round(elapsed,2),**measure(s)));n+=1
  if elapsed>=horizon:break
 w.send('tick freeze')
 # A death packet can arrive between the last poll and the simulation barrier.
 # Wait for the replica's acknowledgement and observe it before computing reward.
 w.query()
 s=w.state()
 trace.append(dict(t=round(time.monotonic()-t,2),**measure(s)))
 # A change in the bridge life counter is an in-world death, independent of input.
 end=trace[-1];deaths=max(0,end['life']-start['life'])
 wood=end['wood']-start['wood'];same=mc.stock_counts(s).get(target.get('name'),0)-mc.stock_counts(w.start).get(target.get('name'),0)
 far=target.get('kind')=='gather' and target['name'].endswith(('_log','_stem')) and target['distance']>=10
 armor=len(end['gear'])-len(start['gear'])
 # Distances, execution receipts and raw action counts do not count as success.
 close=[i for i,f in enumerate([start]+trace) if (f['distance'] if f['distance'] is not None else 100)<=3]
 clear=bool(close and not deaths and close[-1]<len(trace)-2 and len(trace)>=2 and all(f['distance'] is None or f['distance']>=6 for f in trace[-2:]))
 delta=mc.displacement(w.start['pos'],s['pos'])
 stagnant=not ok and not actions and delta<.1 and start['wood']==end['wood'] and r['task']!='wait'
 hp=0 if deaths else (end['hp']-start['hp'])/20
 equip=max(-1,min(1,armor+.4*(end['stock']-start['stock'])+.25*(end['tier']-start['tier'])))
 from reward57 import score
 kind=(r.get('route')or{}).get('kind')or r['task']
 row=dict(label=label,kind=kind,start=start,end=end,deaths=deaths,far=far,dist=target.get('distance'),gain=wood,confirmed=bool(far and same>0 and wood>0),close=bool(close),clear=clear,stagnant=stagnant,ok=ok,actions=actions,urgent=urgent,move=round(delta,2),detail=details,trace=trace)
 if kind=='craft':
  row['product_gain']=int(same)
  row['ok']=bool(ok and same>0)
 row['item']=target.get('name','')
 row['matched']=int(same)
 row["delta"]=mc.inventory_delta(w.start.get("inventory"),s.get("inventory"))
 row['target']=hashlib.sha256(p.fmt([target['name'],target.get('at')]).encode()).hexdigest()[:16] if kind=='gather' and target.get('at') else None
 row['unchanged']=delta<.1 and start['wood']==end['wood'] and start['caps']==end['caps'] and start['hp']==end['hp'] and start['free']==end['free'] and not deaths
 row['failed_effect']=bool(not ok and kind!='wait' and row['unchanged'])
 row['score']=score(row)
 return row
