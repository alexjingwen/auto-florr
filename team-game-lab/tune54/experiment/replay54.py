from pathlib import Path
import sys,time,json,copy,random
from trial54 import prepare
from qwen53 import post
def run():
 files=sorted(Path('private').glob('*.json'))
 print('files',len(files),flush=True)
 store=Path('replay.jsonl')
 done={(d['id'],d['mode'])for d in map(json.loads,store.read_text().splitlines())}if store.exists()else set()
 for i,f in enumerate(files[:int(sys.argv[1])]):
  data=json.loads(f.read_text());modes=sys.argv[2:];random.Random(i+77).shuffle(modes)
  for mode in modes:
   if (i,mode)in done:continue
   b=copy.deepcopy(data['body'])
   if mode!='base':prepare(b,mode)
   t=time.monotonic()
   try:
    x=post('v1/chat/completions',dict(b,seed=54,model='qwen4-35b-a3b',temperature=0,chat_template_kwargs=dict(enable_thinking=False)))
    y=json.loads(x['choices'][0]['message']['content'])['A']
    r=dict(id=i,mode=mode,plan=y,usage=x['usage'],sec=round(time.monotonic()-t,2))
    print(i,mode,y.get('node','')[:9],y['text'][:16],r['sec'],r['usage']['prompt_tokens'],flush=True)
    with store.open('a')as out:print(json.dumps(r,ensure_ascii=False),file=out)
   except Exception as e:print('ERR',i,mode,str(e)[:166],flush=True)
if __name__=='__main__':run()
