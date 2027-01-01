import os,json,sys
from pathlib import Path
os.umask(0o077)
os.environ.update(AUTOPLAY_KB_DB=str(Path('approved.db').resolve()),AUTOPLAY_QWEN_GRPO='0',AUTOPLAY_MC_DISCARD='1')
from world56 import World
import team_mc as mc
for name in sys.argv[1:]:
 with World(Path('seeds')/name,8)as w:
  s=w.start
  routes=mc.planning_offers(s)
  print(name,s['health'],s['food'],s['safety']['tick'],s['safety']['wet'],s['safety']['enemy'],len(s['inventory']),len(routes),s.get('workstation'),[x.get('name') for x in s['options'] if x.get('kind')=='gather'],flush=True)
  Path(name+'.private.json').write_text(json.dumps(s))
