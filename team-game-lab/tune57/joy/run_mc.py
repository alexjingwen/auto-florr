"""One real survival replica per arm. Uses the supplied runtime unchanged and never connects to a public or existing world."""
from pathlib import Path
import os,json,time,sys,contextlib,hashlib,shutil,threading,math,statistics
from collections import Counter
if __name__!='__main__':raise RuntimeError('standalone only')
number,arm,n,run = sys.argv[1:]
assert arm in ('base','no-prefetch','joy','stack','perf','probe')
assert number.isdigit() and 0<int(n)<=100 and run.isalnum()
suite=Path(__file__).resolve().parent
assert Path('seeds').is_dir() and Path('approved.db').exists()
root=Path.home()/'.dsh/team-game'
out=suite/'runs'/run
out.mkdir(parents=True,exist_ok=False,mode=0o700)
home=out/'home'; local=home/'.dsh/team-game'
for s in ('logs','minecraft','training/grpo56'):(local/s).mkdir(parents=True)
for f in ('.minecraft','modelscope-env','.ollama-token-gateway'):
 (home/f).symlink_to(Path.home()/f)
for f in ('app','lumine2','worker-locks','minecraft/mineflayer-bridge','mc-4bit'):
 (local/f).symlink_to(root/f)
for f in ('mc-mission.txt','mc-discard-enabled'):shutil.copyfile(root/f,local/f)
for f in ('enabled','adapter.npz'):
 shutil.copyfile(root/'training/grpo56'/f,local/'training/grpo56'/f)
(local/'training/grpo56/base.npy').symlink_to(root/'training/grpo56/base.npy')
for src in (root/'training').iterdir():
 if src.name not in ('grpo56','actor-reconnect','actor-progress','actor-review'):
  (local/'training'/src.name).symlink_to(src)
sha=(local/'training/grpo56/enabled').read_text().strip()
assert hashlib.sha256((local/'training/grpo56/adapter.npz').read_bytes()).hexdigest()==sha
sys.path[:0]=[str(suite/x) for x in ('testmc','perf','core')]+[str(Path.cwd())]
os.environ.update(HOME=str(home),PYTHONPATH=os.pathsep.join(sys.path[:4]+[os.environ.get('PYTHONPATH','')]),
 AUTOPLAY_QWEN_GRPO='1', AUTOPLAY_MC_DISCARD='1',AUTOPLAY_KB_DB=str(Path('approved.db').resolve()),
 AUTOPLAY_JOY_MC=str(int(arm in ('joy','no-prefetch','stack'))),AUTOPLAY_JOY_MC_PREFETCH=str(int(arm!='no-prefetch')),
 AUTOPLAY_JOY_MC_TRACE=str(out/'trace.jsonl'),AUTOPLAY_JOY_PERF=str(int(arm in ('perf','stack'))),
 AUTOPLAY_JOY_PERF_TRACE=str(out/'perf.jsonl'))
from world56 import World
import team_mc,mc_controller,team_runtime,policy56,mc_trace,resources56
from compact_act_server import resource_issue
assert Path(team_mc.__file__).parent==suite/'testmc'
assert Path(team_runtime.__file__).parent==suite/'perf'
assert mc_controller.BRIDGE_JS.parent==suite/'testmc'
assert Path.home()==home
def write(name,data):
 (out/name).write_text(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False))
if int(number)>=100:
 seed=Path('seeds')/('fresh-%02d'%(int(number)-100))
else:
 seed=sorted(p for p in Path('seeds').iterdir()if p.name.isdigit())[int(number)]
def sample():
 while not stop.is_set():
  try:mem.append(resources56.current())
  except Exception:pass
  stop.wait(1)
mem=[];stop=threading.Event()
while resource_issue(loading=True):time.sleep(5)
threading.Thread(target=sample,daemon=True).start()
with World(seed,8)as w:
 a=w.start
 print(run,arm,'start',a['safety']['tick'],a['health'],a['safety'].get('enemyDistance'),flush=True)
 start={k:a[k] for k in ('pos','health','inventory','food','gear','selected','safety')if k in a}
 meta=dict(seed=int(number),start_hash=hashlib.sha256(json.dumps(start,sort_keys=True).encode()).hexdigest()[:16],tick=a['safety']['tick'],adapter=sha,arm=arm,steps=int(n))
 write('meta.json',meta)
 if arm=='probe':
  print('probe ok');sys.exit()
 # Keep the cloned server frozen through the warmup in every variant.
 while resource_issue(loading=True):time.sleep(3)
 with team_runtime.session('A',compact=True)as pool:
  @contextlib.contextmanager
  def reuse(slots,**kw):
   assert tuple(slots)==('A',)
   yield pool
  team_runtime.session=reuse
  def bound(host,port,user,**kwargs):
   assert host=='127.0.0.1' and port==w.port and user=='AutoTeam_A'
   return w.bot
  mc_controller.start=bound
  t=time.monotonic()
  w.send('tick unfreeze')
  result=team_mc.run(1,int(n),w.port)
  elapsed=time.monotonic()-t
  write('private.json',result)
  trace=[json.loads(line)for line in (out/'trace.jsonl').read_text().splitlines()]
  rows=[json.loads(line) for line in (local/'logs/actor-turns.jsonl').read_text().splitlines()]
  rows=[row for row in rows if row.get('game')=='minecraft' and 'roles'in row]
  stop.set()
  write('memory.json',mem)
  write('summary.json',dict(meta=meta,seconds=round(elapsed,3),records=len(rows),
    deaths=sum('AutoTeam_A ' in s and 'Server thread/INFO' in s and not any(x in s for x in ['left the game','joined the game','lost connection']) for s in w.log),
    measurements=mc_trace.summary(trace)))
  print(run,'end',len(rows),round(elapsed,3),flush=True)
