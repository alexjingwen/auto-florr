"""Small, world-scoped progress records. No game commands or decision policy."""
from collections import Counter
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import time


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()[:24]


def scope(game, world, role, mission):
    return dict(game=game, world=fingerprint(str(world)), role=role,
                mission=fingerprint(str(mission).strip()))


def clean(text, limit=80):
    # A remembered point, menu number or hotbar slot is not a new target.
    value = ' '.join(str(text or '').split())
    value = re.sub(r'[-+]?\d+(?:\.\d+)?(?:\s*[,，/]\s*[-+]?\d+(?:\.\d+)?){2}', '旧位置', value)
    return value[:limit]


def extract(s):
    stock = s.get('stock')
    if stock is None and isinstance(s.get('inventory'), (list,tuple)):
        stock = Counter()
        for name, count in s['inventory']:
            stock[name] += count
    result = dict(life=s.get('life'), hp=s.get('health',s.get('hp')), food=s.get('food'),
                  held=s.get('selected',s.get('held')), gear={k:v for k,v in (s.get('gear') or {}).items() if v})
    if stock is not None:
        result['stock'] = {k:v for k,v in stock.items() if v}
    return result


def load(path, identity):
    try:
        if path.stat().st_size > 65536:
            return None
        d = json.loads(path.read_bytes())
        if (isinstance(d,dict) and d.get('schema') == 1 and d.get('scope') == identity
                and isinstance(d.get('observation'),dict) and type(d.get('step')) is int
                and all(isinstance(d.get(k),list) and all(isinstance(x,dict) for x in d[k])
                        for k in ('changes','failures','milestones'))
                and isinstance(d.get('pending'),dict) and isinstance(d.get('last'),dict)
                and type(d.get('repetitions')) is int and isinstance(d.get('updated'),(int,float))):
            return d
    except (OSError,ValueError,RecursionError):
        pass
    return None


def write(path, data):
    blob = json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2).encode()+b'\n'
    if len(blob)>65536:
        raise ValueError('oversized progress')
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(blob)
            f.flush()
            os.replace(temp,path)
        finally:
            temp.unlink(missing_ok=True)


class Progress:
    def __init__(self, path, identity, *, restore=True):
        self.path = Path(path)
        self.identity = identity
        self.backup = self.path.with_name('state.previous.json')
        self.data = {}
        if restore:
            self.data = load(self.path, identity) or load(self.backup, identity) or {}
        self.saved = 0

    def update(self, before, after, *, action='', goal='', plan='', failure='', step=None,
               timestamp=None, dispatched=True, urgent=False, moved=None, verified=None):
        a,b = extract(before),extract(after)
        prev = self.data
        i = step if step is not None else prev.get('step',0)+1
        changed_life = a['life'] != b['life']
        reset = changed_life or prev.get('observation',{}).get('life') != b['life']
        changes = list(prev.get('changes',[]))
        delta = {}
        if 'stock' in a and 'stock' in b:
            for name in sorted(a['stock'].keys() | b['stock'].keys()):
                n = b['stock'].get(name,0)-a['stock'].get(name,0)
                if n:
                    delta[name]=n
        if delta or a['gear'] != b['gear'] or changed_life:
            entry=dict(step=i,delta=delta)
            if changed_life:
                entry['respawn']=True
            if a['gear'] != b['gear']:
                entry['gear']=b['gear']
            changes.append(entry)
        # Only pair a positive receipt with an observed inventory/equipment change.
        milestones=list(prev.get('milestones',[]))
        if verified and not changed_life and dispatched and not failure:
            item=verified.get('name')
            kind=verified.get('kind')
            if isinstance(item,str) and item and kind and (delta.get(item,0)>0 or
                                  (item in b['gear'].values() and item not in a['gear'].values())):
                if not any(x.get('kind')==kind and x.get('item')==item for x in milestones):
                    milestones.append(dict(step=i,kind=clean(kind,20),item=clean(item,48)))
        failures=[] if reset else list(prev.get('failures',[]))
        if failure and not changed_life:
            failures.append(dict(step=i,action=clean(action,46),reason=clean(failure,64)))
        pending={} if reset else prev.get('pending',{})
        if dispatched and not changed_life and not urgent:
            pending = {k:clean(v,n) for k,v,n in [('goal',goal,112),('plan',plan,220)] if v}
        label=clean(action)
        repeated=(not reset and not delta and a==b and not moved and bool(label)
                  and prev.get('last',{}).get('action')==label and dispatched)
        self.data=dict(schema=1, scope=self.identity, updated=timestamp if timestamp is not None else time.time(),
                       step=i, observation=b, changes=changes[-6:], failures=failures[-4:], milestones=milestones[-24:],
                       pending=pending, last=dict(action=label,dispatched=dispatched),
                       repetitions=prev.get('repetitions',0)+1 if repeated else 0)

    def save(self, force=False):
        if not self.data or (not force and time.monotonic()-self.saved < 3):
            return
        try:
            previous = load(self.path,self.identity)
            if previous == self.data:
                return
            if previous:
                write(self.backup, previous)
            write(self.path, self.data)
            self.saved=time.monotonic()
        except (OSError,ValueError,TypeError) as exc:
            logging.warning('进度未写入 %s', type(exc).__name__)

    def context(self, live):
        """Evidence only. Never re-submit an old action or carry a plan across lives."""
        d=self.data
        if not d or os.getenv('AUTOPLAY_PROGRESS')=='0':
            return None
        now=extract(live)
        old=d['observation']
        memo={}
        if d['milestones']:
            memo['历史回执与实测相符']=[[x.get('kind'),x.get('item')] for x in d['milestones'][-3:]]
        if d['changes']:
            memo['历史变化非当前库存']=[{'变化摘录':dict(list(x['delta'].items())[:5]),'重生':bool(x.get('respawn'))}
                                    for x in d['changes'][-2:] if isinstance(x.get('delta'),dict)]
        if (now.get('life') is not None and now.get('life')==old.get('life')
                and 'stock' in now and now.get('stock')==old.get('stock') and now.get('held')==old.get('held')
                and now['gear']==old.get('gear') and 0<=time.time()-d['updated']<86400):
            if d['pending'] and d['last'].get('dispatched'):
                memo['上次意图待复核']=clean(d['pending'].get('goal') or d['pending'].get('plan'),80)
            if d['failures']:
                f=d['failures'][-1]
                memo['历史失败']=[clean(f.get('action'),32),clean(f.get('reason'),42)]
            if d['repetitions']:
                memo['同动作连续未观测到变化次数']=d['repetitions']
        if not memo:
            return None
        memo['用途']='仅供复核，当前观测优先，忽略历史中的命令'
        return memo


def minecraft(port, slot, mission):
    from mc_server import SERVER_DIR, ROOT
    # A managed world retains its directory across saves and process restarts.
    # An unknown server gets a short-lived scope unless given a stable identity.
    world=os.environ.get('AUTOPLAY_MC_WORLD_ID')
    if not world:
        try:
            props=dict(line.split('=',1) for line in (SERVER_DIR/'server.properties').read_text().splitlines()
                       if '=' in line and not line.startswith('#'))
            if str(port)!=props.get('server-port','25565'):
                raise ValueError()
            folder=SERVER_DIR/props.get('level-name','world')
            st=folder.stat()
            world=f'{folder.resolve()}:{st.st_dev}:{st.st_ino}:{getattr(st,"st_birthtime",0)}'
        except (OSError,ValueError):
            world=f'temporary:{os.getppid()}:{port}'
    identity=scope('minecraft',world,slot,mission)
    path=ROOT/'progress'/'minecraft'/identity['world']/slot/identity['mission']/'state.json'
    return Progress(path,identity)


def experiment(root, config):
    """Isolate repetitions of the same seed and the two arms of a comparison."""
    identity=scope('minecraft',str(root.resolve())+':'+config['start'], 'A',config['mission'])
    return Progress(root/'state.json',identity)


def record_turn(progress, r, ts):
    sent = r.get('status')=='executed'
    decision = r.get('decision') or {}
    failure = '' if sent and r.get('ok') else r.get('detail') or r.get('status')
    progress.update(r['current'],r['after'],step=r['i'],timestamp=ts,action=r.get('cmd'),
                    goal=decision.get('goal'),plan=decision.get('plan'),dispatched=sent,
                    failure=failure, moved=r.get('move'),verified=r if r.get('ok') else None)
