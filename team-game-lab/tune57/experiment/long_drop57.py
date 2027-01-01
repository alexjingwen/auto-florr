"""Matched real rollouts. Identical initial observations, branch-specific decisions thereafter."""
import sys
sys.path.insert(0,"candidate")
import policy56,team_mc,retrieve56
from trials56 import *
from reward57 import components,score
import retrieve56
from pathlib import Path
assert p.__file__==str(Path('candidate/policy56.py').resolve())
def observe(s,mission,prior):
 state=dict(s,pressure56=mc.strategy55.pressure(s,[],'A'))
 _,routes=data(state)
 kb=retrieve56.library({'A':state},[],mission)
 obs=p.describe(state,mission,mc.passages(state),mc.stock_counts(state),mc.strategy55.offer_table(state),kb,prior[-4:])
 return obs,routes
def seed_for(idx):
 if 10<=idx<100:return Path('seeds')/json.loads(Path('family.json').read_text())[str(idx)]
 return sorted(x for x in Path('seeds').iterdir()if x.name.isdigit())[idx%100]
def sample(idx,seq,base,model,split,n=4,length=8):
 key=f'd{idx:03d}-{seq:02d}'
 dest=Path('long')/(key+'.npz')
 if dest.exists():return
 start=time.monotonic()
 print('begin',key,time.strftime('%T'),flush=True)
 with ExitStack()as stack,ThreadPoolExecutor(max_workers=n)as pool:
  worlds=list(pool.map(lambda i:stack.enter_context(World(seed_for(idx),i)),range(n)))
  first=copy.deepcopy(worlds[0].start)
  for w in worlds:compare(w,first)
  danger=first['safety']['night']
  digest=hashlib.sha256(p.fmt(snap(first)).encode()).hexdigest()[:14]
  mission=Path('mission.txt').read_text().strip()
  if seq%3==1:mission='生存优先。按现有物资争取装备实质升级，做到能穿戴更强的护甲。判断最缺的前置条件、采矿能力、产物空间和设施，分步验证。'
  if seq%3==2:mission='生存优先，采回起距至少10格的原木，以实收入包为准。评估不同通路和材料容量，每次观察实际进展。'
  mission+=' 平衡背包容量与升级收益，比较各类物资的重复度、剩余总数和实际用途；评估选择后的连续几步能否推进采集或装备升级。'
  if seq==16:
   mission="生存优先。请用本阶段形成新的采矿或护甲能力。对照知识库和可用配方，从尚未拥有的能力倒推条件。核对设施是否在场、背包现有原料、制作后能否实际装备。清理本身没有分数，保留能完成升级的材料和设施。空位已经够用就关注下一步缺口。合成产物实际新增才算成功。"
  temp=2.0 if seq%2 else 2.40
  rng=np.random.default_rng(576204+idx*709+seq)
  parts=[[]for w in worlds];labels=[[]for w in worlds];paths=[[]for w in worlds];ticks=[first['safety']['tick']]*n
  for step in range(length):
   if Path('stop_trials').exists():raise RuntimeError('operator stop')
   while resource_issue(loading=True):time.sleep(5)
   tasks=[]
   for j,w in enumerate(worlds):
    if step==0 and j:
     pass
    else:
     if step:
      w.view=w.bot.render_view(w.dir/'v.png')
      w.start=w.view['state'];w.start['safety']['tick']=ticks[j]
      if w.start['life']!=parts[j][-1]['end']['life']:raise ValueError('unsampled change in life')
     prior=[[r['label'][:60],r['ok'],r['detail'][:60],r['delta'],r['move']]for r in parts[j][-4:]]
     obs,routes=observe(w.start,mission,prior)
     names=p.display(routes,mc.strategy54.MANEUVER)
     review=p.reflect(obs,list(names))
     if review:obs=dict(obs,阶段复核=review)
     current=p.Decision('minecraft',obs,list(names),base,model,temp)
     if not step:root=current
    selected,path=current.draw(rng)
    role=p.role(names[selected],routes,obs,mc.strategy54.MANEUVER,'parent57')
    labels[j].append(selected)
    if step:
     for pref,value in current.cache.items():root.cache[(step,j)+pref]=value
     paths[j].extend([((step,j)+pref,a)for pref,a in path])
    else:paths[j].extend(path)
    tasks.append((w,names[selected],role,obs))
   print('step',key,step+1,[x[1][:20]for x in tasks],flush=True)
   while resource_issue(loading=True):time.sleep(5)
   fs=[pool.submit(copy_context().run,run_one,*t,8) for t in tasks]
   rows=[f.result()for f in fs]
   for j,(row,w)in enumerate(zip(rows,worlds)):
    tick=w.query()
    row['span']=(tick-ticks[j])%24000;ticks[j]=tick
    parts[j].append(row)
   print('measured',key,step+1,[(r['deaths'],r['gain'],int(r['ok']))for r in rows],flush=True)
  results=[]
  for j,ps in enumerate(parts):
   pair=dict(parts=ps,label=' → '.join(labels[j]),start=ps[0]['start'],end=ps[-1]['end'])
   for k in ('span','deaths','gain','actions','urgent','move'):pair[k]=sum(r[k]for r in ps)
   pair['score']=score(pair)
   pair['components']=components(pair)
   results.append(pair)
  rewards=[a['score']for a in results]
  print('end',key,'scores',rewards,'deaths',[a['deaths'] for a in results],'gain',[a['gain'] for a in results],int(time.monotonic()-start),flush=True)
  draws=[(r['label'],path)for r,path in zip(results,paths)]
  store(dest,root,draws,rewards,'minecraft',split,dict(key=key,digest=digest,tick=first['safety']['tick'],night=danger,horizon=length*8,unique=len({s for s,_ in draws}),results=results))
def main():
 # Only the read-only, on-device scores can be slow while other trials
 # share the worker. No game input is retried in-place.
 read_post=p.post
 def sampled_post(path,body,port=11454,timeout=6):
  return read_post(path,body,port,18 if path=="embeddings" else timeout)
 p.post=sampled_post
 base,model=p.load('.','parent/adapter.npz')
 mc.mc_controller.BRIDGE_JS=Path('candidate/mc_bridge.js').resolve()
 tasks=[tuple(map(int,x.split(',')))for x in sys.argv[1:]]
 # If a whole pre-discard group was lost, replay its world with the complete
 # command vocabulary. Never train on a mixture of branches within a group.
 for i,s in ([] if all(seq==16 for idx,seq in tasks) else [(28,8),(128,7),(131,4)]):
  if not Path(f"long/l{i:03d}-{s:02d}.npz").exists() and (i,s) not in tasks:tasks.append((i,s))
 while resource_issue(loading=True):time.sleep(10)
 with mc.team_runtime.session(['A'],compact=True):
  for idx,seq in tasks+tasks:
   if Path('stop_trials').exists():break
   while resource_issue(loading=True):time.sleep(5)
   while resource_issue():time.sleep(10)
   try:sample(idx,seq,base,model,'dev' if idx in (4,5,7,25,111,127,131,135) else 'train')
   except Exception as e:traceback.print_exc()
if __name__=='__main__':main()
