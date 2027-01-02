"""Read a complete prefix of the append-only event log, verifying every byte."""
from pathlib import Path
import os,json,zlib,collections,hashlib
from joy_trace import fmt,sha
def path(run):
 return Path(json.loads((Path('runs')/run/'trace.json').read_text())['path'])
def events(run,select=None,check=False):
 p=path(run);n=off=0;prev=''
 with p.open('rb') as idx,p.with_name('events.pack').open('rb') as f:
  size=os.fstat(idx.fileno()).st_size
  while idx.tell()<size:
   b=idx.readline()
   if not b.endswith(b'\n') or idx.tell()>size:break
   x=json.loads(b)
   n+=1
   if check:
    h=x.pop('chain')
    assert x['seq']==n and x['offset']==off and prev==x['prev'] and sha(fmt(x))==h,n
    prev=h
    off+=x['size']
   wanted=select is None or x['event'] in select
   if not (wanted or check):continue
   f.seek(x['offset']);data=f.read(x['size'])
   if x['encoding']=='json.z':data=zlib.decompress(data)
   if check: assert sha(data)==x['sha'],n
   if wanted:yield x,data if x['encoding']=='bytes' else json.loads(data)
def runname():return Path('current').read_text().strip()
if __name__=='__main__':
 import sys
 for x,d in events(runname(),sys.argv[1:]):
  print(x['seq'],x['step'],x['event'],str(d)[:220])
