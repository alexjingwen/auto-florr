"""Private on-host read-only log recorder for the continuous AutoPlay experiment."""
import json,os,sys,datetime as dt,time,statistics as st,math,collections,gzip,re
from pathlib import Path
src=Path(os.environ.get('ROOT',Path.home()/'.dsh/team-game'))/'logs'
logs=Path(os.environ.get('S',src.parent/'minecraft/server-26.1'))/'logs'
zero=int(Path('started').read_text())-110 if Path('started').exists() else 0
root=Path("turns")
root.mkdir(exist_ok=True,mode=0o700)
def stamp(t):return time.strftime('%T',time.localtime(t))
def read():
 return [json.loads(p.read_bytes()) for p in sorted(root.glob('*.json'))]
def poll():
 for path in (src/'actor-turns.previous',src/'actor-turns.jsonl'):
  if not path.exists():continue
  for line in path.read_bytes().splitlines():
   if b'"roles"' not in line or b'minecraft' not in line:continue
   try:x=json.loads(line)
   except ValueError:continue
   if x.get('game')!='minecraft'or 'roles' not in x or x['time']<zero or 'A' not in x['roles']:continue
   dest=root/(str(int(x['time']*1000000))+'.json')
   if not dest.exists():
    tmp=dest.with_suffix('.tmp');tmp.write_bytes(line);tmp.replace(dest)
def boundaries(rr):
 return [i for i in range(1,len(rr)) if rr[i]['safety']['A']['tick'] < rr[i-1]['safety']['A']['tick']-12000]
def day(t):return dt.datetime.fromtimestamp(t).date()
def server():
 final=[]
 files=sorted(logs.glob('*.log.gz'))+[logs/'latest.log']
 for f in files:
  if not f.exists() or f.stat().st_mtime<zero:continue
  d=dt.date.fromisoformat(f.name[:10]) if f.suffix=='.gz' else day(f.stat().st_mtime)
  try:
   with (gzip.open if f.suffix=='.gz' else open)(f,'rt',errors='ignore')as lines:
    for s in lines:
     if 'AutoTeam_A ' not in s or 'Server thread/INFO' not in s:continue
     try:t=dt.datetime.combine(d,dt.time.fromisoformat(s[1:9])).timestamp()
     except ValueError:continue
     if t<zero:continue
     msg=s.split('AutoTeam_A ',1)[1].strip()
     if msg.startswith('lost connection'):continue
     kind='join' if msg=='joined the game' else 'leave' if msg=='left the game' else 'death'
     final.append((int(t),kind,msg))
  except (EOFError,FileNotFoundError):continue
 return sorted(final,key=lambda v:v[0])
if __name__=='__main__':
    while not Path('stopwatch').exists():
        poll()
        time.sleep(3)
    poll()
