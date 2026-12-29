"""Game-independent checkpoint and public guide metadata. No input capability."""
import hashlib,json,os,re,time,urllib.parse,urllib.request,xml.etree.ElementTree as ET
from pathlib import Path
from uuid import uuid4

def key(*values):
    return hashlib.sha256(json.dumps(values,sort_keys=True).encode()).hexdigest()

def read(path):
    try:
        obj=json.loads(path.read_text())
        return obj if isinstance(obj,dict) else {}
    except (ValueError,OSError):return {}

def put(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name('.'+uuid4().hex)
    try:
        with tmp.open('x') as f:
            os.chmod(tmp,0o600)
            json.dump(data,f,ensure_ascii=False,indent=2)
        os.replace(tmp,path)
    finally:tmp.unlink(missing_ok=True)

def research(root,name,version,topic):
    query=' '.join(str(x) for x in (name,version,topic) if x)
    file=root/'guides'/(key(query)+'.json')
    old=read(file)
    if old.get('query')==query and 0<=time.time()-old.get('fetched',0)<21600:
        return dict(old,status='cached')
    try:
        url='https://www.bing.com/search?'+urllib.parse.urlencode(dict(format='rss',q=query))
        with urllib.request.urlopen(url,timeout=4) as response:
            feed=ET.fromstring(response.read(512000))
        items=[]
        for item in feed.findall('./channel/item')[:8]:
            link=item.findtext('link','')
            if not link.startswith(('https://','http://')):continue
            text=' '.join((item.findtext('title','')+' '+item.findtext('description','')).split())[:320]
            versions=re.findall(r'(?<![.\d])\d+\.\d+(?:\.\d+)?(?![.\d])',text)
            status=('unknown' if not versions or not version else 'mentioned' if version in versions else 'different')
            items.append(dict(url=link,text=text,feedDate=item.findtext('pubDate'),versions=versions,match=status))
        if not items:raise ValueError('empty')
        doc=dict(query=query,fetched=time.time(),version=version,items=items,status='fresh')
        put(file,doc)
        return doc
    except (OSError,ValueError,ET.ParseError):
        return dict(status='unavailable',items=[],fetched=time.time())

class Stages:
    def __init__(self,root,game,view,goal):
        self.root=root
        self.game=game
        self.view=view
        m=re.match(r'^\[(save|resume)=([\w.-]{1,48})\]\s*(.+)$',goal,re.S)
        self.goal=m[3].strip() if m else goal
        self.slot=m[2] if m else uuid4().hex
        self.resume=bool(m and m[1]=='resume')
        self.events=[]
        self.path=None
        self.guide={}
        self.route=''
        self.enabled=os.getenv('AUTOPLAY_RESEARCH','1')!='0'

    def bind(self,p,obs):
        version=str(obs.get('gameVersion') or self.game.get('version') or '')
        identity=[self.game['id'],self.view,self.game.get('url'),version,
                  obs.get('saveId'),obs.get('worldName'),self.goal,self.slot]
        path=self.root/'sessions'/(key(*identity)+'.json')
        if self.path:
            if self.path!=path:raise ValueError('游戏或存档标识发生变化')
            return
        old=read(path) if self.resume else {}
        if self.resume and old.get('identity')!=key(*identity):
            raise ValueError('未找到匹配游戏、版本、目标及存档的检查点')
        if old and not all(k in old for k in ('task','mission','evidence','version','progress','recent_tasks','events','route')):
            raise ValueError('检查点不完整')
        self.path=path
        self.version=version
        if old:
            changed_view = self.view.startswith('agent-v1') and (
                not old.get('mcView') or old['mcView'] != obs.get('view'))
            for field in ('task','mission','evidence','version','progress','recent_tasks'):
                if changed_view and field not in ('mission','version'):
                    continue
                setattr(p,field,old[field])
            self.events=old['events']
            self.route='' if changed_view else old['route']
            print('[续跑] 上次任务仅作参考，按最新画面重新验收',flush=True)
        print('[阶段记录]',path,flush=True)

    def sources(self,name,topic):
        if not self.enabled:return []
        from concurrent.futures import ThreadPoolExecutor
        queries=[topic,topic+' progression requirements',topic+' controls common mistakes']
        with ThreadPoolExecutor(max_workers=3) as pool:
            docs=list(pool.map(lambda q:research(self.root,name,self.version,q),queries))
        items={}
        for i in range(8):
            for doc in docs:
                if i<len(doc['items']):
                    item=doc['items'][i]
                    items.setdefault(item['url'],item)
        self.guide=dict(next((d for d in docs if d['items']),docs[0]),items=list(items.values()),queries=queries)
        print('[攻略]',self.guide['status'],len(self.guide['items']),flush=True)
        return [x['text'] for x in self.guide['items'] if x['match']!='different'][:6]

    def review(self,result,frame,state,prior):
        # Keep measurements separate from the model's visual interpretation.
        measured={k:state[k] for k in ('hud','acceptance','inventory','pos','health','score','level') if k in state}
        prior['observed']=measured
        prior['frame']=hashlib.sha256(Path(frame).read_bytes()).hexdigest()
        # Web goals are verified locally. A changing frame alone cannot
        # validate a wait, an unknown control or an unconfirmed completion.
        if self.view.startswith('adaptive:web:') and result.get('control') != 'native':
            if result.get('control') == 'done' and (state.get('acceptance') or {}).get('complete') is True:
                return
            if result.get('control') != 'wait':
                prior['rejected']='没有可核实的达标或终局证据，重新观察'
            result['control']='wait'
            result['stage']='continue' if prior['task'] else 'start'
            return
        if result.get('stage')=='advance':
            last=self.events[-1] if self.events else {}
            if not prior['task'] or not prior['criterion']:
                result['stage']='start'
            elif (last.get('frame')==prior['frame'] and last.get('prior',{}).get('observed')==measured):
                result['stage']='continue'
                result['control']='native'
                prior['rejected']='画面和可测状态均未变化'
            else:
                prior['review']='Qwen 根据当前画面与状态判断，非独立验收'
        if result.get('control')=='done' and (state.get('acceptance') or {}).get('complete') is False:
            result['control']='native'
            result['stage']='continue' if prior['task'] else 'start'
            prior['rejected']='实测验收条件尚未满足'

    def record(self,p,result,frame,prior):
        obs=dict(time=time.time(),frame=prior['frame'],
                 prior=prior,stage=result.get('stage'),assessment=result.get('assessment'),
                 task=p.task,criterion=p.evidence,version=p.version,control=p.control)
        self.events=(self.events+[obs])[-40:]
        data={k:getattr(p,k) for k in ('task','mission','evidence','version','progress','recent_tasks')}
        if self.view.startswith('agent-v1'):
            data['mcView']=p.mc_view
        put(self.path,dict(data,identity=self.path.stem,slot=self.slot,game=p.name,goal=p.goal,
            gameVersion=self.version,route=p.profile.get('route',''),events=self.events,
            sources=self.guide,quote=p.profile.get('guide_notes','')))
