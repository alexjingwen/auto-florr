from trial54 import prepare
from choices54 import DIRECT,enumerate_choices
import time,copy,json,random
from pathlib import Path
from qwen53 import post
files=sorted(Path('private').glob('*.json'))
for i in [21,23,24,22,25,0,1,3,4,5,2]:
 data=json.loads(files[i].read_text())
 b=data['body']
 prepare(b,'brief')
 c=b['messages'][1]['content'];obs=json.loads(c[1]['text'][2:])
 d=b['response_format']['json_schema']['schema']['properties']['A']
 labels=enumerate_choices(obs,d)
 c[1]['text']='A '+json.dumps(obs,ensure_ascii=False,separators=(',',':'))
 b['messages'][0]['content']=DIRECT
 t=time.monotonic()
 try:
  x=post('v1/chat/completions',dict(b,seed=54,model='qwen4-35b-a3b',temperature=0,chat_template_kwargs=dict(enable_thinking=False)))
  y=json.loads(x['choices'][0]['message']['content'])['A']
  y['text']=labels[y['text']]
  r=dict(id=i,mode='codes',plan=y,usage=x['usage'],sec=round(time.monotonic()-t,2))
  print(i,y['text'][:16],y['node'],y['evidence'][:29],r['sec'],flush=True)
  with open('codes.jsonl','a')as out:print(json.dumps(r,ensure_ascii=False),file=out)
 except Exception as e:print('ERR',i,str(e)[:166],flush=True)
