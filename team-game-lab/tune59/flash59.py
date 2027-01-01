"""One private llama-server. Yield memory to the host's periodic shared inference jobs.
No game state, goal or action is visible to the resource scheduler."""
import json,os,subprocess,re,sys,time,urllib.request,runpy,threading,socket,statistics
from pathlib import Path
import think59,resources56
from compact_act_server import resource_issue
BASE=Path.home()
SHARED=BASE/'.cache/gmlx/server-127-0-0-1-8090.log'
PORT=11558
NAME=think59.models['flash'][1]
def history():
 # Inspect timestamps of the host's recurring tiny health requests only.
 if not SHARED.exists():return [],0
 with SHARED.open('rb') as f:
  f.seek(max(0,os.fstat(f.fileno()).st_size-524288))
  lines=f.read().decode('utf-8','replace')
 times=[]
 for match in re.finditer(r'^\[req\] (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) .*? prompt=\d+ gen=[12] .*?total=([\d.]+)s',lines,re.M):
  times.append(time.mktime(time.strptime(match[1],'%Y-%m-%d %H:%M:%S'))-float(match[2]))
 return times[-16:],SHARED.stat().st_mtime
def forecast(times):
 diffs=[b-a for a,b in zip(times,times[1:]) if b-a>30]
 if len(diffs)<2:return None
 period=statistics.median(diffs[-6:])
 if abs(diffs[-1]-period)>8:return None
 return times[-1]+period
def read(ep):
 with urllib.request.urlopen(f'http://127.0.0.1:{PORT}/'+ep,timeout=1.5)as r:return json.load(r)
class Server:
 def __init__(self,run):
  self.ready=threading.Event()
  self.done=threading.Event()
  self.log=Path('host-'+run+'.jsonl').resolve()
  self.stderr=Path('backend-'+run+'.log').resolve()
  self.proc=None
  self.failure=None
  self.busy=False
  self.epoch=0
 def note(self,what,**kw):
  with self.log.open('a')as f:print(json.dumps(dict(t=time.time(),event=what,**kw)),file=f)
 def launch(self):
  global PORT
  # Use an OS-allocated loopback port per generation, avoiding TIME_WAIT on a recently closed socket.
  with socket.socket() as sock:
   sock.bind(('127.0.0.1',0))
   PORT=sock.getsockname()[1]
  think59.models['flash']=(PORT,NAME)
  m=BASE/'models/qwen3.8-flash-next'
  exe=BASE/'.local/ollama-qwen4/bin/llama-server'
  args=[exe,'-m',next(m.glob('*-UD-Q4_K_XL-00001-of-00004.gguf')),'--alias',NAME,'--host','127.0.0.1','--port',str(PORT),'--mmproj',m/'mmproj-F16.gguf','-c','32768','-np','1','-fa','on','-b','512','-ub','512','--jinja']
  with self.stderr.open('ab') as log:
   self.proc=subprocess.Popen(args,stdout=log,stderr=subprocess.STDOUT,env={**os.environ,'HOME':str(BASE)})
  self.epoch+=1;self.note('launch')
 def release(self,what):
  self.ready.clear()
  if self.proc is None:return
  self.note(what,busy=self.busy)
  if self.proc.poll()is None:
   self.proc.terminate()
   try:self.proc.wait(timeout=6)
   except subprocess.TimeoutExpired:self.proc.kill();self.proc.wait()
  self.proc=None
 def loop(self):
  mtime=-1;next_probe=None;paused=0;last=0;above=False;generation=False
  installed=int(subprocess.check_output(['sysctl','-n','hw.memsize']))/2**30
  baseline=0
  backoff=0
  try:
   while not self.done.is_set():
    now=time.time()
    changed=SHARED.stat().st_mtime if SHARED.exists() else 0
    if changed!=mtime:
     times,mtime=history();next_probe=forecast(times)
    if now-last>=1.2:
     r=resources56.current();last=now
     if self.proc is None:baseline=r['wired']
     # Reserve enough physical capacity for the private mapping and VM headroom.
     headroom=installed-r['wired']
     above=((r['load']or 0)>=.885 or r['pressure']>1 or headroom<installed*.23
            or r['swap']>16000 or r['disk']<50 or (self.proc is not None and r['wired']-baseline>105))
    left=(next_probe-now if next_probe else 999)
    if above or now-mtime<6 or -8<left<4:
     if above and self.proc is not None:
      self.note('memory',wired=r['wired'],load=r['load'],base=baseline)
      backoff=now+20
     self.release('yield');generation=False
     paused=now+1.5
    elif -8<left<22:
     self.ready.clear()
     if not self.busy:self.release('reserve');generation=False
    elif not self.proc and now>max(paused,backoff) and left>33 and baseline+90<installed*.77 and not resource_issue(loading=True):
     self.launch()
    elif self.proc:
     if self.proc.poll()is not None:raise RuntimeError('private server exited')
     if not generation:
      try:
       if read('health').get('status')=='ok':
        assert read('v1/models')['data'][0]['id']==NAME
        generation=True;self.note('ready')
      except (OSError,ValueError):pass
     if generation:self.ready.set()
    self.done.wait(.35)
  except BaseException as e:
   self.note('fault',name=type(e).__name__,reason=str(e)[:190]);self.failure=e
  finally:self.release('exit')
 def wait(self):
  t=time.monotonic()
  while not self.ready.wait(.2):
   if self.failure:raise self.failure
   if self.done.is_set()or time.monotonic()-t>125:raise TimeoutError('no free inference slot')
 def request(self,*a,**kw):
  start=time.monotonic()
  self.wait()
  self.busy=True
  try:
   out,meta=original(*a,**kw)
   meta['service_ms']=meta['ms']
   meta['ms']=round(1000*(time.monotonic()-start))
   meta['queued_ms']=max(0,meta['ms']-meta['service_ms'])
   return out,meta
  finally:self.busy=False
original=think59.ask
def main():
 os.umask(0o077)
 run=sys.argv[1]
 assert run.isalnum()
 think59.models['flash']=(PORT,NAME)
 host=Server(run)
 thread=threading.Thread(target=host.loop,daemon=True);thread.start()
 think59.ask=host.request
 try:
  host.wait()
  if run=='probe':
   sys.argv=['schema.py','flash']
   runpy.run_path('schema.py',run_name='__main__')
  else:
   sys.argv=['bench59.py','flash',run,'72000']
   runpy.run_path('bench59.py',run_name='__main__')
 finally:
  host.done.set();thread.join(timeout=15)
if __name__=='__main__':main()
