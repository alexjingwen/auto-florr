"""Qwen-only revision log. No controllers, game input, screenshots or shell calls."""
import argparse, collections, hashlib, json, os, re, sqlite3
from pathlib import Path
from contextlib import closing


ROOT=Path.home()/'.dsh/team-game'
DB=Path(os.environ.get('AUTOPLAY_KB_DB',ROOT/'knowledge.sqlite3'))
SOURCES={
 'minecraft':('https://www.minecraft.net/en-us/article/how-survive-your-first-night-minecraft',
              'https://www.minecraft.net/en-us/article/how-survive-your-first-day',
              'https://www.minecraft.net/en-us/article/how-craft',
              'https://minecraft.wiki/w/Tutorials/Beginner%27s_guide',
              'https://minecraft.fandom.com/wiki/Tutorials/Beginner%27s_guide',
              'https://www.minecraft.net/en-us/article/minecraft-for-beginners'),
 'florr':('https://florrio.fandom.com/wiki/Petals','https://iogameguide.com/guides/florr-io-guide.html',
          'https://gamocean.com/game/florr-io')}
from knowledge_prompts import EDIT as PROMPT, REVIEW, outcome

CORE={'op','target','condition','claim','verify','evidence','related'}
DETAIL={'goal','exception','fallback','support'}

def encode(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)

def key(x):
    return hashlib.sha256(encode(x).encode()).hexdigest()

def connect(path):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path,timeout=2)
    db.execute('CREATE TABLE IF NOT EXISTS revisions(game TEXT, seq INTEGER, batch TEXT, request TEXT, answer TEXT, digest TEXT, PRIMARY KEY(game,seq), UNIQUE(game,batch))')
    return db

def validate(data,old,sources):
    if isinstance(data,dict) and 'assessment' in data:
        if not isinstance(data['assessment'],str) or not 1<=len(data['assessment'].strip())<=600:
            raise ValueError('invalid assessment')
        data={k:v for k,v in data.items() if k!='assessment'}
    if not isinstance(data,dict) or set(data)!={'changes'} or not isinstance(data['changes'],list) or len(data['changes'])>6:
        raise ValueError('invalid changes')
    seen=set()
    for c in data['changes']:
        if not isinstance(c,dict) or set(c) not in (CORE, CORE|DETAIL):
            raise ValueError('invalid fields')
        if c['op'] not in ('add','revise','retire') or not isinstance(c['target'],str):
            raise ValueError('invalid op')
        t=c['target']
        if (c['op']=='add' and t) or (c['op']!='add' and (t not in old or t in seen)):
            raise ValueError('invalid target')
        if t: seen.add(t)
        if 'support' in c and c['support'] not in ('documented','observation','hypothesis'):
            raise ValueError('invalid support')
        for f in ('condition','claim','verify','goal','exception','fallback'):
            if f not in c: continue
            s=c[f]
            if not isinstance(s,str) or not 1<=len(s.strip())<=220 or re.search(r'[\x00-\x1f]|<\||https?://',s):
                raise ValueError('invalid text')
        for f,known in [('evidence',sources),('related',old)]:
            v=c[f]
            if not isinstance(v,list) or len(v)>8 or any(not isinstance(i,str) or i not in known for i in v) or len(set(v))!=len(v):
                raise ValueError('unknown reference')
        if not c['evidence'] or t in c['related']:
            raise ValueError('unsubstantiated change')

def apply(old,sources,data,seq):
    validate(data,old,sources)
    nodes=dict(old)
    for i,c in enumerate(data['changes']):
        n=c['target'] or f'n{seq}.{i}'
        if c['op']=='retire':
            del nodes[n]
        else:
            nodes[n]=dict(c,id=n,revision=seq,kinds=sorted({sources[e]['kind'] for e in c['evidence']}))
    return nodes

def request(game,nodes,sources,model):
    string=dict(type='string')
    kinds={v.get('kind') for v in sources.values()}
    support=(['documented'] if 'web' in kinds else [])+(['observation'] if 'aggregate' in kinds else [])+['hypothesis']
    fields=dict(op=dict(type='string',enum=['add','revise','retire']),target=string,
                condition=string,claim=string,goal=string,exception=string,verify=string,fallback=string,
                support=dict(type='string',enum=support),
                evidence=dict(type='array',items=dict(type='string',enum=list(sources))),
                related=dict(type='array',items=string))
    def obj(props):
        return dict(type='object',additionalProperties=False,properties=props,required=list(props))
    schema=obj(dict(changes=dict(type='array',items=obj(fields))))
    catalog={k:{f:v for f,v in n.items() if f not in ('op','target','evidence')} for k,n in nodes.items()}
    payload=dict(game=game,existing=catalog,evidence=sources)
    system=PROMPT
    missing={k:sorted(DETAIL-set(n)) for k,n in nodes.items() if not DETAIL<=set(n) and 'web' in n.get('kinds',[])}
    if missing and 'web' in kinds:
        payload['incomplete']=missing
        system+='\n本次首要任务为旧条目补全。incomplete 列出每个编号的缺失字段。旧条目只有事实和验收，尚不能用来规划。缺失字段本身就是知识增量，不适用同义去重。逐项核对原文，能核实就 revise 原编号，保留事实并补全目标、例外、失败备选和证据类型。缺少原文支持时在 assessment 中具体指出未改的原因。先给出逐条核对简报 assessment，限200字，再给出 changes。'
        schema=obj(dict(assessment=string,changes=dict(type='array',items=obj(fields))))
    elif 'web' in kinds:
        system+='\n本次为新资料归纳。先在 assessment 中逐来源列出可核实的事实与现有库的差异，限200字。不同主题不算重复。检查原料、操作前提、产出、风险与例外。已有条目未涵盖的独立机制要 add。区分文中明确的结果和未说明的细节，不为填满六条而扩写。完全无增量时说明原因。'
        schema=obj(dict(assessment=string,changes=dict(type='array',items=obj(fields))))
    else:
        schema=obj(dict(changes=dict(type='array',items=obj(fields))))
    return dict(model=model,temperature=0,stream=False,enable_thinking=False,max_tokens=3000,
                response_format=dict(type='json_schema',json_schema=dict(name='knowledge',strict=True,schema=schema)),
                messages=[dict(role='system',content=system),dict(role='user',content=encode(payload))])

def history(db,game,version=None):
    nodes,seq,digest={},0,''
    limit=version if version is not None else 2**31
    for rev,body,ans,check in db.execute('SELECT seq,request,answer,digest FROM revisions WHERE game=? AND seq<=? ORDER BY seq',(game,limit)):
        payload=json.loads(json.loads(body)['messages'][1]['content'])
        if rev!=seq+1 or payload['game']!=game or key([digest,rev,body,ans])!=check:
            raise ValueError('broken revision chain')
        nodes=apply(nodes,payload['evidence'],json.loads(ans),rev)
        seq,digest=rev,check
    if version is not None and version!=seq:
        raise ValueError('unknown revision')
    return seq,digest,nodes

def maintain(db,game,sources):
    import qwen_planner as qwen
    if not sources: raise ValueError('empty sources')
    batch=key([sources,PROMPT,REVIEW if set(sources)=={'session'} else '',qwen.MODEL,6])
    if db.execute('SELECT 1 FROM revisions WHERE game=? AND batch=?',(game,batch)).fetchone():
        return 'unchanged'
    seq,last,nodes=history(db,game)
    visible=dict(sorted(nodes.items(),key=lambda kv:(-kv[1]['revision'],kv[0]))[:16])
    body=request(game,visible,sources,qwen.MODEL)
    if set(sources)=={'session'}:
        body['messages'][0]['content']+='\n'+REVIEW
        schema=body['response_format']['json_schema']['schema']
        schema['properties']={'assessment':dict(type='string'),**schema['properties']}
        schema['required']=['assessment','changes']
    raw=encode(body)
    result=qwen.send_plan(body,screen=False)
    try:
        if set(sources)=={'session'} and 'groups' in sources['session'] and 'assessment' not in result:
            raise ValueError('missing review')
        validate(result,visible,sources)
        for node in result['changes']:
            if any(v.get('kind')=='web' or 'groups' in v for v in sources.values()) and not DETAIL<=set(node):
                raise ValueError('missing details')
            kinds={sources[i]['kind'] for i in node['evidence']}
            prior=visible.get(node['target'],{})
            if 'web' in prior.get('kinds',[]) and 'web' not in kinds:
                raise ValueError('aggregate cannot replace web evidence')
            if node.get('support')=='observation' and 'aggregate' not in kinds:
                raise ValueError('missing observation')
            if node.get('support')=='documented' and 'web' not in kinds:
                raise ValueError('missing documentary evidence')
    except ValueError as exc:
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS rejected(game TEXT, request TEXT, answer TEXT, reason TEXT)')
            db.execute('INSERT INTO rejected VALUES(?,?,?,?)',(game,raw,encode(result),str(exc)))
        raise
    answer=encode(result)
    digest=key([last,seq+1,raw,answer])
    with db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT COALESCE(MAX(seq),0) FROM revisions WHERE game=?',(game,)).fetchone()[0]!=seq:
            raise ValueError('concurrent revision')
        db.execute('INSERT INTO revisions VALUES(?,?,?,?,?,?)',(game,seq+1,batch,raw,answer,digest))
    return dict(version=seq+1,changes=len(result['changes']),digest=digest)

def experience(game):
    """Only numeric aggregates and predefined receipt categories leave local logs."""
    counts=collections.Counter()
    path=ROOT/'logs/actor-turns.jsonl'
    if not path.is_file(): return {}
    with path.open('rb') as f:
        f.seek(max(0,path.stat().st_size-524288))
        if f.tell(): f.readline()
        for line in f:
            try: r=json.loads(line)
            except ValueError: continue
            if not isinstance(r,dict) or r.get('game')!=game: continue
            if game=='minecraft':
                for a in (r.get('results') or {}).values():
                    status=a.get('status') if isinstance(a,dict) else None
                    if status=='respawned': counts['respawned']+=1
                    if not isinstance(status,dict): continue
                    op=status.get('kind')
                    if op in ('craft','gather','place','eat','equip'):
                        signal=outcome(a)
                        if signal: counts[op+'_'+signal]+=1
                        counts[op+('_confirmed' if status.get('ok') else '_failed')]+=1
                        if op=='gather' and status.get('detail') in ('目标已变化','No path to the goal!','Block not in view','wood pickup unconfirmed'):
                            counts['gather_'+status['detail']]+=1
                        if op=='gather' and a.get('gained'): counts['gather_with_inventory_gain']+=1
                counts['protective_pauses']+=int('shelter' in r)
            elif game=='florr':
                counts['continued_after_defeat']+=len(r.get('continued',[]))
                for k,v in (r.get('combat') or {}).items():
                    stance=v.get('stance')
                    if stance in ('fight','travel','escape'):
                        counts[stance+'_decisions']+=1
                        a=(r.get('inputs') or {}).get(k)
                        if isinstance(a,dict): counts[stance+'_acknowledged']+=1
    return dict(+counts)

def transitions(game):
    """Adjacent observations only. Never include player, location, chat, image or raw event."""
    path=ROOT/'logs/actor-turns.jsonl'
    if not path.is_file(): return []
    last={}
    totals=collections.defaultdict(collections.Counter)
    with path.open('rb') as f:
        f.seek(max(0,path.stat().st_size-524288))
        if f.tell(): f.readline()
        for line in f:
            try: r=json.loads(line)
            except ValueError: continue
            if not isinstance(r,dict) or r.get('game')!=game: continue
            t=r.get('time',0)
            if not isinstance(t,(float,int)): continue
            if 'shelter' in r or 'continued' in r or 'recovery' in r:
                last.clear()
                continue
            for k,v in (r.get('roles') or {}).items():
                if game=='florr':
                    c=r.get('combat',{}).get(k,{})
                    hp,action=c.get('hp'),c.get('stance')
                    if action not in ('fight','travel','escape','lumine2'): continue
                    ack=isinstance((r.get('inputs') or {}).get(k),dict)
                    risk=bool(c.get('targets'))
                else:
                    hp=(r.get('health') or {}).get(k)
                    action=(v.get('route') or {}).get('kind') if isinstance(v,dict) else None
                    if action not in ('gather','craft','equip','eat','place','secure'): action='other'
                    ack=(r.get('inputs') or {}).get(k)==1
                    risk=bool(((r.get('safety') or {}).get(k) or {}).get('enemy'))
                if type(hp) not in (float,int) or hp<=0:
                    last.pop(k,None)
                    continue
                if k in last:
                    then,prior,group=last[k]
                    if 0<t-then<=20:
                        counts=totals[group]
                        counts['pairs']+=1
                        counts['lower_next_hp']+=int(hp<prior)
                        counts['higher_next_hp']+=int(hp>prior)
                last[k]=(t,hp,(action,ack,risk))
    return [dict(observed_mode=g[0],input_ack=g[1],threat_or_marker=g[2],**counts)
            for g,counts in sorted(totals.items()) if counts['pairs']>=2][:20]


def review(game):
    stats=experience(game)
    if not stats: return {}
    return {'session':dict(kind='aggregate',counts=stats,groups=transitions(game),
        scope='本机近期同一游戏多版本混合统计，不代表某个模型版本。回执不等于达标。仅评估可复查的历史观察，指出需要什么对照才能确认原因。')}


def collect(game):
    import guide_lookup
    sources={}
    for url in SOURCES[game]:
        if url.startswith('https://www.minecraft.net/'):
            # These pages may include several hundred KB of navigation before the article.
            from urllib.request import Request,urlopen
            try:
                with urlopen(Request(url,headers={'User-Agent':guide_lookup.UA}),timeout=8) as response:
                    html=response.read(2500000).decode('utf-8','ignore')
                main=re.search(r'<main\b[^>]*>(.*?)</main>',html,re.S|re.I)
                text=guide_lookup.strip_html(main.group(1) if main else html)
            except OSError:
                continue
        else:
            text=guide_lookup.fetch(url,timeout=6)
        if not text: continue
        lines=list(dict.fromkeys(' '.join(l.split()) for l in text.splitlines() if len(l.strip())>=100))
        # Prefer paragraph text to navigation. Retain document order.
        excerpt='\n'.join(l[:650] for l in lines if len(l)>150)[:3600]
        if len(excerpt)<100: continue
        sources['web'+str(len(sources)+1)]=dict(kind='web',url=url,text=excerpt)
    stats=experience(game)
    if stats: sources['session']=dict(kind='aggregate',counts=stats,scope='recent log sample, mixed policies, no causal labels')
    return sources

def snapshot(game,path=None,version=None):
    path=Path(path or DB)
    if not path.is_file():
        if version is not None: raise ValueError('missing pinned database')
        return {}
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=.25)) as db:
        seq,digest,nodes=history(db,game,version)
        reviews=[]
        for rev,answer in db.execute('SELECT seq,answer FROM revisions WHERE game=? AND seq<=? ORDER BY seq DESC LIMIT 10',(game,seq)):
            opinion=json.loads(answer).get('assessment')
            if opinion: reviews.append(dict(revision=rev,assessment=opinion))
    return dict(game=game,version=seq,digest=digest,nodes=nodes,reviews=reviews[:2])

def context(game):
    """Read-only planning context. Never start a maintenance call inside a turn."""
    pin=os.getenv('AUTOPLAY_KB_'+game.upper())
    if pin=='off': return {}
    if pin is None:
        from knowledge_prompts import experiment
        trial=experiment(game)
        if trial: return trial
    try:
        snap=snapshot(game,version=int(pin) if pin is not None else None)
        if not snap: return {}
        snap.pop('reviews',None)
        nodes=sorted(snap.pop('nodes').values(),key=lambda v:(-v['revision'],v['id']))[:8]
        snap['nodes']=[{f:n[f] for f in ('id','condition','claim','goal','exception','verify','fallback','support','kinds','revision') if f in n} for n in nodes]
        return snap
    except (OSError,ValueError,TypeError,KeyError,sqlite3.Error):
        if pin is not None: raise
        return {}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['learn','review','replay','show'])
    parser.add_argument('game',choices=list(SOURCES))
    parser.add_argument('--db',type=Path,default=DB)
    parser.add_argument('--version',type=int)
    args=parser.parse_args()
    if args.action in ('learn','review'):
        sources=collect(args.game) if args.action=='learn' else review(args.game)
        with closing(connect(args.db)) as db:
            print(encode(maintain(db,args.game,sources)))
    else:
        snap=snapshot(args.game,args.db,args.version)
        if not snap: raise SystemExit('没有知识库')
        if args.action=='replay': snap['nodes']=len(snap['nodes'])
        print(encode(snap))

if __name__=='__main__': main()
