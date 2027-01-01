"""Alternate paired inference on frozen observations. No messages to a game."""
import time,os,json,sys
from pathlib import Path
os.umask(0o077)
os.environ.update(AUTOPLAY_KB_DB=str(Path('approved.db').resolve()),AUTOPLAY_QWEN_GRPO='0',AUTOPLAY_KB_MINECRAFT='46',AUTOPLAY_MC_DISCARD='1')
import team_mc as mc, policy56 as p, retrieve56, quick59,think59
from compact_act_server import resource_issue
import resources56,hashlib,re
mission=Path('mission.txt').read_text().strip()
def digest(x):return hashlib.sha256(p.fmt(x).encode()).hexdigest()
original=Path('bench58.py').read_text()
exec(original[original.index('def observe('):original.index('def role(')].replace('def observe(', 'def prior('))
for arm in sys.argv[1:]:
 for j,case in enumerate('abc'):
  s=json.loads(Path(case+'.private.json').read_text())
  old,keys,routes,info=prior(s,[],[],{},0)
  menu=list(json.loads(old[-1]['content'])['选项'].values())
  short=quick59.prompt(json.loads(old[-1]['content'])['现场'],menu,p.fmt,p.observation_only)
  assert json.loads(short[-1]['content'])==json.loads(old[-1]['content'])
  for variant in (['old','fast'] if j%2==0 else ['fast','old']):
   budget=448 if variant=='old' else 144
   msg=old if variant=='old' else short
   while resource_issue():time.sleep(3)
   def ask(model,messages,**kwargs):
    return think59.ask(model,messages,**kwargs,reasoning_effort='low'if variant=='old'else 'high',reasoning_budget_tokens=budget)
   models=think59.models
   d,m=decide(msg)
   ok=bool(d and 1<=d['choice']<=len(keys))
   record=dict(arm=arm,case=case,variant=variant,ms=m['ms'],think=m['think'],valid=ok,tokens=m.get('completion'),prompt=m.get('prompt'),finish=m.get('finish'),error=m.get('error'),kind=routes.get(keys[d['choice']-1],{}).get('kind','visual')if ok else '',memory=resources56.current()['load'])
   with open('speed.jsonl','a')as f:print(json.dumps(record),file=f)
   print(record,flush=True)
   if m.get('error'):sys.exit(1)
