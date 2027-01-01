"""Both local text planners get identical first observations and the complete unfiltered menu.
Shared Qwen4 briefing and Lumine2 executor. Never runs against a public or existing world."""
import math,sys,re,time,os,json,hashlib,copy
from pathlib import Path
from compare import run,fmt
from hot import Gate
from long_drop57 import seed_for,observe,World,snap,run_one,p,mc,resource_issue,compare
from logistics57 import score,components
def trial(arm,world,mission,length,gate,opening):
 w=world;rows=[];memory=[];times=[];meta=[];digest=None
 for i in range(length):
  if i:
   tick=w.query()
   w.view=w.bot.render_view(w.dir/'v.png')
   w.start=w.view['state'];w.start['safety']['tick']=tick
   if w.start['life']!=rows[-1]['end']['life']:raise ValueError("unsampled change in life")
  obs,menu=observe(w.start,mission,memory)
  options=p.display(menu,mc.strategy54.MANEUVER)
  choices=sorted(options)
  # Reuse the initial prompt only for strictly matched states and identical menus.
  if not i:
   if not opening:opening.update(choices=choices,obs=obs)
   else:
    if opening['choices']!=choices:raise ValueError("unmatched initial menu")
    obs=opening['obs']
  # No rank, slot, coordinates, prior reward, or chosen action is passed into the prompt.
  msg=[dict(role='system',content=p.MC_SYS+p.MC+"\n输出格式改为仅输出所选完整指令对应的编号。一个十进制整数，不要解释。"),
       dict(role='user',content=fmt(dict(现场=obs,选项={str(k+1):s for k,s in enumerate(choices)}))+"\n只输出一个编号。")]
  if not i:digest=hashlib.sha256(fmt(msg).encode()).hexdigest()[:16]
  gate.wait()
  out,info=run(arm,msg,str(i),12)
  gate.finish()
  times.append(info['ms'])
  m=re.fullmatch(r'\s*([1-9][0-9]*)\s*',out)
  valid=m is not None and 1<=int(m[1])<=len(choices)
  if valid:
   label=options[choices[int(m[1])-1]]
   role=p.role(label,menu,obs,mc.strategy54.MANEUVER,'duel')
  else:
   label='无可解析输出'
   role=dict(task='wait',text=label)
  gate.wait()
  r=run_one(w,label,role,obs,8)
  rows.append(r);memory.append([label[:60],r['ok'],r['detail'][:60],r['delta'],r['move']])
  meta.append(dict(valid=valid,n=len(choices),kind=r['kind'],item=r['item'],ok=r['ok'],actions=r['actions'],urgent=r['urgent'],gain=r['gain'],far=r['far'],received=r['confirmed'],deaths=r['deaths'],free=r['end']['free'],moved=r['move']))
  print(arm,i,r['kind'],r['ok'],r['gain'],r['deaths'],times[-1],flush=True)
 total=dict(parts=rows,deaths=sum(r["deaths"]for r in rows))
 return dict(arm=arm,prompt=digest,receipts=meta,ms=times,score=score(total),components=components(total))
def main():
 mc.mc_controller.BRIDGE_JS=Path('candidate/mc_bridge.js').resolve()
 assert Path('live/results/gear.json').exists()
 gate=Gate()
 mission=Path('mission.txt').read_text().strip()
 dest=Path("duel/field");dest.mkdir(exist_ok=True)
 while resource_issue(loading=True):time.sleep(5)
 with mc.team_runtime.session(['A'],compact=True):
  for j,idx in enumerate(map(int,sys.argv[1:])):
   try:
    out=dest/f'run{idx}.json'
    if out.exists():continue
    first=None;pair=[];opening={}
    for arm in (['35','flash'] if j%2==0 else ['flash','35']):
     while resource_issue(loading=True):time.sleep(6)
     with World(seed_for(idx),8) as w:
      if first is None:first=copy.deepcopy(w.start)
      else:compare(w,first)
      pair.append(trial(arm,w,mission,3,gate,opening))
    exact=pair[0]['prompt']==pair[1]['prompt']
    report=dict(seed=idx,same_first_prompt=exact,night=first['safety']['night'],arms=pair)
    out.write_text(json.dumps(report,indent=2,allow_nan=False))
    print('matched',idx,exact,flush=True)
   except Exception as e:
    import traceback; traceback.print_exc()
    print('excluded',idx,type(e).__name__,flush=True)
if __name__=="__main__":main()
