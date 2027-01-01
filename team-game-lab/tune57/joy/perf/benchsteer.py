"""Steering benchmark, log only timings and equality, never images."""
from pathlib import Path
import cv2
import os,json,time,statistics,math,sys
import combat50,team_runtime
from compact_act_server import resource_issue
def q(data):
 x=sorted(data)
 return [round(x[math.ceil(p*len(x))-1],3)for p in (.5,.95)]
def guard():
 while resource_issue(loading=True):time.sleep(5)
def bench(paths,flag):
 guard()
 dest=Path("steer"+str(flag)+".jsonl").resolve()
 assert not dest.exists()
 os.environ.update(AUTOPLAY_JOY_PERF_TRACE=str(dest),AUTOPLAY_JOY_PERF=str(flag),AUTOPLAY_JOY_SUFFIX=str(flag))
 out=[];elapsed=[]
 with team_runtime.session("B",compact=True)as slots:
  for i,(path,recheck)in enumerate([paths[0]]+paths):
   guard()
   frame=cv2.imread(str(path))
   opts=combat50.vectors(frame.shape[0])
   request=dict(moves=opts[1:]if recheck else opts,buttons=[None,'Space','Shift'],uniform=True,retry=True,recheck=recheck)
   start=time.monotonic()
   resp=team_runtime.infer("B",str(path),"观察最近威胁与可通行方向，探索并保持安全距离。你是画面中心角色，指针相对角色的方向控制移动。",steering=request)
   wall=round(1000*(time.monotonic()-start),1)
   if i:
    out.append(resp.get('action'));elapsed.append(wall)
   print(flag,i,wall,bool(resp.get("action")),flush=True)
 lines=[v for v in map(json.loads,dest.read_text().splitlines())if 'steering_ms'in v][1:]
 assert len(lines)==len(out)
 return dict(n=len(out),wall_ms=q(elapsed),predict_ms=q([r['steering_ms']for r in lines]),skipped_tokens=[r['suffix']for r in lines],tokens=[r['generated']for r in lines],parsed=sum(bool(x)for x in out)),out
if __name__=='__main__':
 root=Path(sys.argv[1])
 files=sorted(root.glob('*.png'))
 assert len(files)>=4
 feed=[(files[(len(files)*j)//4],v)for j in range(4) for v in [True,False]]
 a,x=bench(feed,0);b,y=bench(feed,1)
 report=dict(base=a,optimized=b,identical=sum(u==v and u is not None for u,v in zip(x,y)))
 print(report,flush=True)
 Path('steering.json').write_text(json.dumps(report,indent=2))
