"""Private survival replicas only. All choices, goals and memory are produced by the selected model."""
import os,sys,time,json,threading,hashlib,shutil,re,statistics,math
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from think59 import ask,models
import quick59,gzip
if __name__!='__main__':raise RuntimeError('standalone only')
os.umask(0o077)
arm,run,goal=sys.argv[1:];goal=int(goal)
assert arm in models and run.isalnum() and 0<=goal<=96000
root=Path.home()/'.dsh/team-game'
out=Path('runs').resolve()/run
out.mkdir(parents=True,exist_ok=False)
home=out/'home';local=home/'.dsh/team-game'
for s in ('logs','minecraft','training'):(local/s).mkdir(parents=True)
for f in ('.minecraft','modelscope-env','.ollama-token-gateway'):(home/f).symlink_to(Path.home()/f)
for f in ('app','lumine2','worker-locks','minecraft/mineflayer-bridge','mc-4bit'):(local/f).symlink_to(root/f)
for f in ('mc-mission.txt','mc-discard-enabled'):shutil.copyfile(root/f,local/f)
for src in (root/'training').iterdir():
 if src.name not in ('grpo56','actor-reconnect','actor-progress','actor-review'):
  (local/'training'/src.name).symlink_to(src)
shutil.copyfile('approved.db',out/'kb.db')
os.environ.update(HOME=str(home),AUTOPLAY_KB_MINECRAFT='46',AUTOPLAY_QWEN_GRPO='0',AUTOPLAY_MC_DISCARD='1',AUTOPLAY_KB_DB=str(out/'kb.db'))
from world56 import World
import team_mc as mc,team_runtime,policy56 as p,retrieve56,resources56
from compact_act_server import resource_issue,ResourceBusy
assert Path(mc.__file__).resolve().parent==Path('frozen').resolve()
assert Path.home()==home and mc.game_knowledge.DB==out/'kb.db'
mission=Path('mission.txt').read_text().strip()
scenario=run[0];assert scenario in ('a','b','c')
seed=Path('seeds')/scenario
def digest(x):
 return hashlib.sha256(json.dumps(x,ensure_ascii=False,sort_keys=True,allow_nan=False).encode()).hexdigest()
def filehash(f):
 with open(f,'rb')as a:return hashlib.file_digest(a,'sha256').hexdigest()
def write(f,d): (out/f).write_text(p.fmt(d))
def add(f,d):
 with (out/(f+'.jsonl')).open('a')as a:print(p.fmt(d),file=a)
def stamp():return round(time.monotonic()-origin,3)
def snap(s):
 r=s['safety']
 return dict(hp=s['health'],food=s['food'],pos=s.get('pos'),stock=mc.stock_counts(s),gear=p.equipment(s),held=s.get('selected'),life=s['life'],station=s.get('workstation'),free=s.get('capacity',{}).get('free'),enemy=r.get('enemy'),distance=r.get('enemyDistance'),tick=r.get('tick'),wet=r.get('wet'))
def observe(s,hist,records,agenda,span):
 state=dict(s,pressure56=mc.strategy55.pressure(s,records,'A'))
 routes=mc.planning_offers(state)
 lines=mc.passages(state)
 routes.update(mc.routes_for(state));routes.update(mc.strategy54.walking_choices(lines))
 kb=retrieve56.library({'A':state},records[-4:],mission)
 obs=p.describe(state,mission,lines,mc.stock_counts(state),mc.strategy55.offer_table(state),kb,hist[-6:])
 obs['已经过游戏刻']=span
 if agenda:obs['你上次的计划与阶段验收']=agenda
 menu=p.display(routes,mc.strategy54.MANEUVER)
 choices=sorted(menu)
 msg=quick59.prompt(obs,choices,p.fmt,p.observation_only)
 return msg,[menu[k] for k in choices],routes,dict(kb=kb.get('version'),nodes=len(obs.get('资料',[])),options=len(choices),prompt_hash=digest(msg))
def decide(msg):
 start=time.monotonic()
 try:
  text,meta=ask(arm,msg,limit=1152,timeout=105,reasoning_effort='high',reasoning_budget_tokens=144,response_format=quick59.FORMAT)
 except Exception as e:
  return {},dict(ms=round(1000*(time.monotonic()-start)),think=False,error=type(e).__name__)
 if meta['model']!=models[arm][1] or not meta['think'] or meta['finish']!='stop':return {},meta
 try:
  text=re.sub(r'^\s*```(?:json)?\s*|\s*```\s*$','',text)
  a=json.loads(text)
  if type(a) is dict:
   meta['format']={k:type(a[k]).__name__ for k in ('choice','views','plan','goal')if k in a}
   for key in ('choice','views'):
    if type(a.get(key)) is str and a[key].strip().isascii() and a[key].strip().isdigit():a[key]=int(a[key].strip())
  if (type(a) is dict and type(a.get('choice')) is int and
      all(isinstance(a.get(k),str) and a[k].strip() for k in ('plan','goal'))):
   return {k:a.get(k) for k in ('choice','views','plan','goal')},meta
 except (ValueError,TypeError):pass
 return {},meta
def role(label,routes,d):
 r=dict(task='wait' if label=='等待观察' else 'play',text=label,policy=arm)
 if label in routes:r['route']=routes[label]
 elif r['task']=='play':
  r.update(verify=d['goal'],views=d['views'])
  if label==mc.strategy54.MANEUVER:r['delegated']=True
  else:r['text']=d['goal']
 return r
def runtime_hash():
 root=Path(mc.__file__).resolve().parent
 return digest({f.name:filehash(f) for f in sorted(root.iterdir())if f.is_file()and f.suffix in ('.py','.js')})
def prepare(w):
 s=w.start
 initial=dict(snap=snap(s),inventory=s['inventory'],angles=[s.get('yaw'),s.get('pitch')])
 msg,choices,routes,meta=observe(s,[],[],{},0)
 rules=gzip.open(seed/'data/minecraft/game_rules.dat').read()
 keep=bool(rules.split(b'keep_inventory')[1][0])
 conf=dict(scenario=scenario,keep=keep,effort='high',budget=144,arm=arm,goal=goal,app=runtime_hash(),code=digest([filehash(f) for f in ('bench59.py','world56.py','think59.py','resources56.py','quick59.py')]),model=models[arm][1],start=digest(initial),tick=s['safety']['tick'],mission=filehash('mission.txt'),knowledge=filehash('approved.db'),seed=digest([(str(f.relative_to(seed)),filehash(f))for f in sorted(seed.rglob('*')) if f.is_file()]),**meta)
 write('start.json',conf)
 write('initial.private.json',initial)
 print(run,'opening',conf['tick'],conf['start'][:10],conf['prompt_hash'][:10],meta['kb'],meta['nodes'],len(choices),flush=True)
 assert meta['kb']==46
 if goal==0:
  reply,stat=decide(msg)
  print(stat, 'valid',bool(reply and 1<=reply['choice']<=len(choices)),flush=True)
  write('probe.json',dict(meta=stat,reply=reply))
  return
 return msg,choices,routes,meta
# --- drive ---
def healthcheck():
 global fault
 while not stop.is_set():
  try:
   rec=resources56.current()
   add('resource',rec)
   if (rec['pressure']>1 or rec['swap']>18360 or rec['disk']<45 or (rec['load'] or 0)>=.89):halt.set()
   else:halt.clear()
   if rec['pressure']>=4 or rec['swap']>19456 or rec['disk']<40:fault='resource ceiling reached'
  except Exception as e:add('alerts',dict(error=type(e).__name__))
  stop.wait(3)
def report_clock(w):
 global since,clock
 x=w.query()
 elapsed=(x-clock)%24000
 if elapsed>3200:raise ValueError(('discontinuous clock',elapsed))
 clock=x;since+=elapsed
 add('clock',dict(t=stamp(),tick=clock,span=since))
def risk(w):
 a=w.bot._request({'type':'risk'},timeout=5)['data']
 add('risk',dict(t=stamp(),life=a['life'],hp=a['health'],food=a['food'],risk=a['safety'],stock=mc.stock_counts(a)))
 return a
def event(s):return dict(health={'A':s['health']},safety={'A':s['safety']})
def vision(w,r,records,life):
 t=stamp()
 view=w.bot.render_view(w.dir/'v.png')
 seen=view['state']
 if seen['life']!=life or not seen['health']>0:return 0
 if r.get('delegated'):
  pred=mc.team_vision.infer_step('A',view['path'],r['verify'])
 else:pred=mc.predict_step('A',view,r,records[-3:])
 a=pred.get('action')
 n=0
 if a:
  fresh=mc.risk_check({'A':w.bot})['A']
  if fresh['life']==life and fresh['health']>0 and not halt.is_set():
   try:
    # Each observation gets an independent action. The bridge releases at the packet boundary.
    w.bot.continuous=False
    n=len(w.bot.apply(a))
   except RuntimeError as err:
    if 'input cancelled' not in str(err):raise
 add('vision',dict(t=t,end=stamp(),mode=view.get('mode'),urgent=bool(r.get('urgent')),sent=n,life=life))
 return n
def fresh_threat(s,last):
 new=mc.new_emergency({'A':s},event(last))
 if not new and s['health']<last['health']:new=mc.emergency_roles({'A':s},event(last))
 return new and new['A']
def act(w,r,s,records):
 if r['task']=='wait':return 0,'wait',True
 if mc.native_option(r):
  reply=mc.verified_interaction(w.bot,s,r)
  return int(bool(reply)),str((reply or {}).get('detail') if reply else '目标已变化')[:170],bool(reply and reply.get('ok'))
 n=0;last=s
 for step in range((mc.strategy55.delegation(r)or (1,))[0]):
  if since>=goal or halt.is_set():break
  a=risk(w)
  if a['life']!=s['life'] or a['health']<=0:break
  urgent=fresh_threat(a,last)
  if urgent:
   vision(w,urgent,records,a['life'])
   return n,'新威胁打断',False
  n+=vision(w,r,records,s['life'])
  last=a
  if step%5==4:report_clock(w)
 return n,'已发视觉输入' if n else '无输入',bool(n)
def gather_menu(s,routes):
 return [{k:o.get(k)for k in ('name','distance','visible','variant')}|dict(uid=digest([o['name'],o.get('at')])[:12])
         for r in routes.values() if r.get('kind')=='gather' for o in [s['options'][r['index']]]]
def actor(w,prepared,pool):
 global clock,since,origin
 clock=w.start['safety']['tick'];since=0
 agenda={};hist=[];records=[];i=0;bad=0;missing=0
 origin=time.monotonic()
 w.send('tick unfreeze')
 add('clock',dict(t=0,tick=clock,span=0))
 while since<goal:
  if fault:raise RuntimeError(fault)
  if halt.is_set() or resource_issue():
   add('alerts',dict(t=stamp(),event='resource wait'))
   time.sleep(2);report_clock(w);continue
  if i:
   s=w.state();report_clock(w)
   if since>=goal:break
   s['safety']['tick']=clock
   if s['health']<=0:
    risk(w);time.sleep(.35);continue
   msg,names,routes,info=observe(s,hist,records,agenda,since)
  else:s=w.start;msg,names,routes,info=prepared
  i+=1;t=stamp();begin=since
  last=s;interrupted=False;urgent=0
  add('poll',dict(i=i,t=t,span=begin,life=s['life'],**info))
  pending=pool.submit(decide,msg)
  next_clock=t+2.9;gate_begin=None
  while True:
   try:pending.result(timeout=.45)
   except TimeoutError:pass
   if fault:raise RuntimeError(fault)
   if stamp()>=next_clock or pending.done():
    report_clock(w);next_clock=stamp()+min(3,max(.1,(goal-since)/20))
   if since>=goal:break
   a=risk(w)
   if a['life']!=s['life']:interrupted=True
   u=fresh_threat(a,last)
   if u or (urgent and mc.emergency_roles({'A':a},event(last))):
    interrupted=True
    if not halt.is_set():
     u=u or mc.emergency_roles({'A':a},event(last))['A']
     try:
      vision(w,u,records,a['life']);urgent+=1
     except ResourceBusy:halt.set()
     except (TimeoutError,RuntimeError) as err:
      add('alerts',dict(t=stamp(),error=type(err).__name__,reason='urgent'))
   last=a
   if pending.done():
    if interrupted or not (halt.is_set() or resource_issue()):break
    if gate_begin is None:gate_begin=stamp()
    if stamp()-gate_begin>=18:break
    time.sleep(.44)
  if since>=goal:
   end=w.state()
   write('boundary.json',dict(t=stamp(),span=since,tick=clock,state=snap(end),pending=i))
   d,meta=pending.result()
   add('censored',dict(i=i,meta=meta,span=since,t=t,urgent=urgent))
   return end
  d,meta=pending.result();valid=bool(d and 1<=d['choice']<=len(names))
  label=names[d['choice']-1] if valid else ''
  if label==mc.strategy54.MANEUVER and not (type(d.get('views')) is int and d['views']>0):valid=False
  r=role(label,routes,d) if valid else {}
  route=r.get('route')or {}
  target=s['options'][route['index']] if 'index'in route else {}
  b=w.state();report_clock(w)
  at=stamp();dispatch=since
  kind=route.get('kind')or ('move' if route.get('direction') else 'delegate' if r.get('delegated') else r.get('task','invalid'))
  if valid and not interrupted:agenda=dict(plan=d['plan'],goal=d['goal'])
  ok=False;n=0;detail=''
  if since>=goal:status='boundary'
  elif not valid:status='invalid'
  elif interrupted or b['life']!=s['life'] or b['health']<=0:status='stale'
  elif halt.is_set() or resource_issue():status='resource'
  else:
   status='executed'
   try:
    n,detail,ok=act(w,r,s,records)
   except ResourceBusy:
    status='resource'
   except (RuntimeError,TimeoutError)as e:
    detail='执行故障 '+type(e).__name__
    add('alerts',dict(t=stamp(),error=str(e)[:120]))
   time.sleep(.35)
  after=w.state();report_clock(w)
  delta=mc.inventory_delta(b.get('inventory'),after.get('inventory'))
  move=mc.displacement(b.get('pos'),after.get('pos'))
  dead=after['life']-s['life']
  receipt=dict(i=i,t=t,at=at,end=stamp(),span=begin,dispatch=dispatch,until=since,meta=meta,valid=valid,status=status,
    cmd=label,decision=d,gate=round(at-gate_begin,3) if gate_begin is not None else 0,kind=kind,name=target.get('name',''),uid=digest([target.get('name'),target.get('at')])[:12] if target.get('at') else None,
    distance=target.get('distance'),visible=target.get('visible'),gather=gather_menu(s,routes),menu=[(v.get('kind'),v.get('name'))for v in routes.values()],
    before=snap(s),current=snap(b),after=snap(after),dead=dead,urgent=urgent,inputs=n,ok=ok,detail=detail,move=move,delta=delta,**info)
  receipt.update(raw_recipes=[o['name'] for o in s.get('options',[]) if o['kind']=='craft'],table_products=s.get('tableProducts',[]),mining=s.get('mining',[]),recipe=target.get('cost',[]),quantity=target.get('count'),requires_table=target.get('table'))
  add('turn',receipt)
  bad=bad+1 if meta.get('error') else 0
  missing=missing+1 if not meta.get('think') else 0
  if bad>=3:raise RuntimeError('inference transport failed')
  if missing>=25:raise RuntimeError('thinking unconfirmed in 25 consecutive responses')
  hist.append([label[:85],ok,detail[:90] or status,delta,move,dict(重生=dead,生命变化=round(after['health']-s['health'],2),决策秒=round(meta['ms']/1000,1),应急帧=urgent)])
  records.append(dict(roles={'A':r},inputs={'A':n},results={'A':dict(status='respawned' if dead else dict(kind=kind,ok=ok),delta=delta)},
   observedRisk={'A':dict(health=s['health'],safety=s['safety'])},plannerSeconds=meta['ms']/1000,**event(after)))
  records=records[-6:];hist=hist[-6:]
  print(run,i,since,meta['ms'],meta['think'],kind,status,ok,after['life'],flush=True)
  if not valid:time.sleep(.55)
 end=w.state()
 write('boundary.json',dict(t=stamp(),span=since,tick=clock,state=snap(end)))
 return end
halt=threading.Event(); stop=threading.Event();fault=''
while resource_issue(loading=True):time.sleep(5)
threading.Thread(target=healthcheck,daemon=True).start()
try:
 with team_runtime.session(['A'],compact=True),World(seed,8)as w,ThreadPoolExecutor(1)as pool:
  prepared=prepare(w)
  if goal:
   if os.getenv('REFERENCE59'):
    x=json.loads((out.parent/os.environ['REFERENCE59']/'start.json').read_text())
    y=json.loads((out/'start.json').read_text())
    assert all(x[k]==y[k] for k in x if k not in ('arm','model')), 'nonmatching start'
   final=actor(w,prepared,pool)
   assert since>=goal
   (out/'server.private.log').write_text(''.join(w.log))
   write('done.json',dict(t=stamp(),app=runtime_hash(),span=since,tick=clock,life=final['life'],arm=arm,goal=goal))
finally:stop.set()
