"""One owned worker at a time. Compare responses on exactly the same private frames."""
from pathlib import Path
import sys,time,json,os,statistics,math
from compact_act_server import resource_issue
import team_runtime
def benchmark(frames,mode):
 path=Path(f'latency{mode}.jsonl').resolve()
 assert not path.exists()
 os.environ['AUTOPLAY_JOY_PERF_TRACE']=str(path)
 os.environ['AUTOPLAY_JOY_PERF']=str(mode)
 while resource_issue(loading=True):time.sleep(10)
 out=[]
 with team_runtime.session('A',compact=True)as slots:
  json.dumps(slots)
  assert slots['A']['action44']
  for i,f in enumerate(frames):
   while resource_issue(loading=True):time.sleep(3)
   a=time.monotonic()
   value=team_runtime.infer('A',f.resolve(),'根据当前画面寻找安全的通路，判断前方是否受阻。')
   t=1000*(time.monotonic()-a)
   if not value.get('action'):raise ValueError('no action')
   out.append([value['action'],round(t,3)])
 data=[json.loads(line)for line in path.read_text().splitlines()]
 assert len(data)==len(frames)*2,(len(data),len(frames))
 assert all(r['owned']==bool(mode)for r in data if 'owned'in r)
 def stats(x):
  x=sorted(x[1:])
  return [round(statistics.median(x),2),round(x[math.ceil(.95*len(x))-1],2)]
 times={k:stats([r[k]for r in data if k in r])for k in ('check_ms','decode_ms','prep_ms','vision_and_link_ms','ocr_and_cursor_ms','refine_and_action_ms','total_ms')}
 times['wall_ms']=stats([t for v,t in out]);times['peak_gib']=round(max(r.get('peak_gib',0)for r in data),2)
 print(mode,times,flush=True)
 return times,[v for v,t in out]
if __name__=='__main__':
 frames=sorted(Path('../testframes').glob('*.png'))
 assert len(frames)>=4
 feed=frames[:1]+frames*4
 a,u=benchmark(feed,0);b,v=benchmark(feed,1)
 report=dict(frames=len(frames),timed=len(u)-1,base=a,changed=b,identical=sum(i==j for i,j in zip(u[1:],v[1:])))
 print('matched', report['identical'],flush=True)
 Path('comparison.json').write_text(json.dumps(report,indent=2))
