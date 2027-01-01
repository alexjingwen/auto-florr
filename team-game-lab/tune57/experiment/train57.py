"""Token GRPO for Qwen's constrained command decoder.
The transformer is frozen. Every non-forced token contributes to output.weight
LoRA. No scorer model, hidden answer hints or game-specific channels.
"""
from pathlib import Path
import numpy as np,json,math,sys,collections,os
from policy56 import load,softmax,distribution
from reward57 import score
import logistics57
def read(f):
 with np.load(f,allow_pickle=False)as data:
  e=json.loads(str(data['info']))
  e['nodes']=[tuple(data[f'{i}{k}']for k in 'hip')for i in range(e['nodes'])]
 e['id']=f.stem;e['live']='results'in e['meta']
 if e['live']:
  for r in e['meta']['results']:
   if 'kind'not in r:r['kind']='craft' if r['label'].startswith('合成 ')else 'wait' if r['label']=='等待观察'else 'other'
  actual=[score(r)for r in e["meta"]["results"]]
  assert np.allclose(e["reward"],actual,atol=1e-6)
  assert len(e['paths'])==4 and all(len(r['parts'])==8 for r in e['meta']['results'])
  # Validate stored first-pass reward before introducing a second objective.
  for r in e["meta"]["results"]:
   assert logistics57.score(r,0)==r['score']
   r['sample_score']=r['score']
   r['components']=logistics57.components(r)
   r['score']=logistics57.score(r)
  e['reward']=[r['score']for r in e['meta']['results']]
 return e
def ratios(path,now,old):
 return [now[int(i)][a]/old[int(i)][a]for i,a in path.items()]
def sampled_gradient(p,old,pref,adv,act,weight,eps=.2,beta=.04):
 # d min(r*A,clip(r)*A)/dz, plus exact categorical forward KL at visited prefix.
 ratio=p[act]/old[act]
 ok=((adv>=0)&(ratio<=1+eps))|((adv<0)&(ratio>=1-eps))
 direct=np.bincount(act,weights=adv*weight*ratio*ok,minlength=len(p))
 g=direct-direct.sum()*p
 lr=np.log(p/pref)
 return g-beta*weight.sum()*p*(lr-p@lr)
def prepare(e,base,model,scale,rng):
 # Real outcomes must come from executing this behavior policy. Cached branches
 # of auxiliary games can be resampled on policy because their rewards are known.
 logits=[];ref=[];old=[]
 for h,ids,prob in e['nodes']:
  raw=base[ids]@h
  logits.append(raw.astype(np.float64));ref.append(softmax(raw/e['temp']))
  p=distribution(base,h,ids,model,e['temp'])
  if e['live'] and not np.allclose(p,prob,atol=2e-5,rtol=5e-5):
   raise ValueError(f"{e['id']}: off-policy rollout")
  old.append(p)
 if model is not None and not e['live'] and e['split']=='train':
  ps=e['meta']['paths'];labels=list(ps)
  chance=np.array([math.prod(old[int(i)][j]for i,j in ps[t].items())for t in labels])
  assert abs(chance.sum()-1)<1e-5
  draws=rng.choice(len(labels),16,p=chance/chance.sum())
  e['paths']=[ps[labels[j]]for j in draws]
  e['reward']=[np.dot(e['meta']['grades'][labels[j]],[1,-1.5,-.4,-.2,-.8])for j in draws]
 rewards=np.asarray(e['reward'] if not e['live'] else [logistics57.score(r,e.get('logistics',1))for r in e['meta']['results']],float)
 # The small floor stabilizes near-ties caused by floating health differences.
 adv=(rewards-rewards.mean())/max(.05,rewards.std())
 e.update(raw=logits,old=old,ref=ref,adv=adv)
 e['uses']=[]
 for i in range(len(logits)):
  obs=[(adv[k],path[str(i)],scale/(len(adv)*len(path)))for k,path in enumerate(e['paths'])if str(i)in path]
  if not obs:e['uses'].append(None);continue
  u,j,w=zip(*obs);e['uses'].append((np.array(u),np.array(j),np.array(w)))
def update(batch,base,init=None,steps=6,lr=.003,beta=.04,seed=57,reference='parent'):
 rng=np.random.default_rng(seed)
 assert all(e['split']=='train'for e in batch)
 rank=8;scale=.02
 ids=np.unique(np.concatenate([t[1]for e in batch for t in e['nodes']]))
 if init is None:
  A=rng.normal(0,.01,(rank,base.shape[1]));B=np.zeros((len(ids),rank))
 else:
  assert np.isclose(init[2],scale)
  ids=np.union1d(ids,np.nonzero(np.any(init[1]!=0,axis=1))[0])
  A=init[0].copy().astype(float);B=init[1][ids].copy().astype(float)
 freq=collections.Counter('live' if e['live'] else e['game']for e in batch)
 assert freq['live'] and len(freq)>3
 for e in batch:
  bucket='live' if e['live'] else e['game']
  weight=(.55 if e['live']else .2 if bucket=='minecraft'else .25/(len(freq)-2))/freq[bucket]
  prepare(e,base,init,weight,rng)
  if reference=='parent':e['ref']=e['old']
  e['ix']=[np.searchsorted(ids,t[1]) for t in e['nodes']]
 m=[np.zeros_like(x)for x in(A,B)];v=[x.copy()for x in m]
 for step in range(1,steps+1):
  dA=np.zeros_like(A);dB=np.zeros_like(B)
  for e in batch:
   for i,((h,row,_),use,ix)in enumerate(zip(e['nodes'],e['uses'],e['ix'])):
    if use is None:continue
    z=A@h
    p=softmax((e['raw'][i]+scale*(B[ix]@z))/e['temp'])
    g=sampled_gradient(p,e['old'][i],e['ref'][i],*use,beta=beta)*scale/e['temp']
    dA+=np.outer(g@B[ix],h)
    dB[ix]+=np.outer(g,z)
  for j,(d,X)in enumerate(zip((dA,dB),(A,B))):
   m[j]=.9*m[j]+.1*d;v[j]=.99*v[j]+.01*d*d
   X+=lr*m[j]/(1-.9**step)/(np.sqrt(v[j]/(1-.99**step))+1e-8)
  yield dict(A=A.astype('f'),B=B.astype('f'),ids=ids,scale=scale)
def model_of(w,base):
 b=np.zeros((len(base),len(w['A'])),dtype='f');b[w['ids']]=w['B']
 return w['A'],b,w['scale']
def evaluate(rows,base,model,split):
 hits=collections.defaultdict(list);kl=[];changes=0;paired=[];relative=[];risk=0;ess=[];dist=[];gear=[];mortality=[];packing=[];kl_old=[]
 for e in rows:
  if e['split']!=split:continue
  probs=[];prior=[]
  for h,ids,old in e['nodes']:
   p=distribution(base,h,ids,model,e['temp']);q=distribution(base,h,ids,None,e['temp'])
   probs.append(p);prior.append(q);kl.append(p@np.log(p/q))
  if e['live']:
   old=[n[2]for n in e["nodes"]]
   kl_old.extend(p@np.log(p/q) for p,q in zip(probs,old))
   logs=np.array([np.sum(np.log(ratios(t,probs,old)))for t in e["paths"]])
   # Limit the contribution of a single extremely likely branch at scoring time.
   w=np.exp(np.clip(logs,-math.log(4),math.log(4)))
   w=w/w.sum()
   ess.append(1/np.dot(w,w))
   for key,stats in [('remote',dist),('equipment',gear),('life',mortality),('logistics',packing)]:
    vals=np.array([r['components'][key]for r in e['meta']['results']])
    stats.append(float(vals@w-vals.mean()))
   re=np.array(e['reward']);paired.append(float((re@w)/w.sum()));relative.append(float(paired[-1]-re.mean()))
  else:
   def choose(ps):
    return next(s for s,path in e['meta']['paths'].items() if all(int(ps[int(i)].argmax())==a for i,a in path.items()))
   pick=choose(probs);changes+=int(pick!=choose(prior))
   grad=e['meta']['grades'][pick];hits[e['game']].append(grad[0]);risk+=grad[1]
 n=sum(len(v)for v in hits.values())
 def avg(x):return float(np.mean(x))if x else 0.
 return dict(logistics_shift=avg(packing),ess=avg(ess),behavior_kl=avg(kl_old),remote_shift=avg(dist),gear_shift=avg(gear),survival_shift=avg(mortality),total=n,hits=int(sum(sum(v)for v in hits.values())),risk=int(risk),changed=changes,per={k:[int(sum(v)),len(v)]for k,v in hits.items()},kl=float(np.mean(kl))if kl else 0.,groups=len(paired),paired=float(np.mean(paired))if paired else 0.,shift=float(np.mean(relative))if relative else 0.)
def dataset(folder='long'):
 return [read(p)for d in ('aux',folder)for p in sorted(Path(d).glob('*.npz'))]
def value(rec):
 a,b=rec['train'],rec['dev']
 return (b['hits']/max(1,b['total'])-.1*b['risk']+b['shift']+.25*a['shift']
  +.20*(a['remote_shift']+a['gear_shift'])+.35*(b['remote_shift']+b['gear_shift'])
  -.15*b['behavior_kl']-.08*a['behavior_kl'])
def qualifies(r,parent):
 d=r['dev'];t=r['train'];base=parent['dev']
 return (d['groups']>=2 and t['groups']>=5 and d['risk']<=base['risk']
   and d['hits']>=base['hits'] and all(d['per'][k][0]>=h for k,(h,_) in base['per'].items() if k!='minecraft')
   and d['ess']>=2.8 and t['ess']>=2.8 and max(d['behavior_kl'],t['behavior_kl'])<.045
   and d['survival_shift']>=-.045 and value(r)>value(parent))
def main(tag='round5',folder='long',parent='parent/adapter.npz'):
 rows=dataset(folder)
 train=[e for e in rows if e['split']=='train' and (not e['live'] or e['meta']['unique']>1)]
 base,initial=load('.',parent)
 out=Path(tag);out.mkdir(exist_ok=True)
 reports=[];best=-math.inf;choice=None
 live=[e for e in train if e['live']]
 print('groups',len(train),len(live),'differing real',sum(np.ptp(x['reward'])>0 for x in live),flush=True)
 assert not ({e['meta'].get('group') for e in train if not e['live']}&{e['meta'].get('group')for e in rows if e['split']!='train' and not e['live']})
 assert not ({e['meta']['digest'] for e in live}&{e['meta']['digest']for e in rows if e['split']!='train' and e['live']})
 assert all(e['split'] in ('dev','train') for e in rows if e['live'])
 def record(name,m):
  r=dict(name=name,train=evaluate(train,base,m,'train'),dev=evaluate(rows,base,m,'dev'))
  reports.append(r)
  a,b=r['train'],r['dev']
  v=value(r)
  print(name,a['hits'],b['hits'],round(a['shift'],5),round(b['shift'],5),round(b['behavior_kl'],5),round(v,6),flush=True)
  return r
 record('base',None)
 parent_rec=record('parent',initial)
 assert abs(parent_rec['dev']['shift'])<.0005
 for weight in [0.,1.]:
  for e in live:e["logistics"]=weight
  for k,(lr,penalty,ref) in enumerate(((.0008,.10,'parent'),(.002,.08,'parent'),(.005,.04,'parent'),(.003,.12,'base'))):
   for step,w in enumerate(update(train,base,initial,8,lr,penalty,reference=ref),1):
    if step not in (2,4,6,8):continue
    name=f'v{int(weight)}-g{k}-{step}';m=model_of(w,base);r=record(name,m)
    r.update(logistics=weight,lr=lr,beta=penalty,reference=ref,accepted=qualifies(r,parent_rec))
    if value(r)>best and r['accepted']:
     best=value(r);choice=name;np.savez(out/'adapter.npz',**w)
 report=dict(selected=choice,groups=[e['id']for e in live],metrics=reports)
 (out/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False))
 if choice is None:raise ValueError('no eligible model')
 _,chosen=load('.',str(out/'adapter.npz'))
 report['final']={sp:{k:evaluate(rows,base,m,sp)for k,m in [('base',None),('parent',initial),('trained',chosen)]}for sp in ('test','challenge')}
 (out/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False))
 print('selected',choice)
if __name__=='__main__':main(*sys.argv[1:])
