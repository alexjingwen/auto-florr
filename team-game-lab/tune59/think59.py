import os,time,urllib.request,json,sys,re
models={'35':(11439,'qwen4-35b-a3b'),'flash':(8090,'qwen3.8-flash-next')}
def ask(arm,msg,limit=2048,timeout=105,**options):
 port,name=models[arm]
 body=dict(model=name,messages=msg,temperature=.45,top_p=.90,max_tokens=limit,chat_template_kwargs=dict(enable_thinking=True),reasoning_effort='low',reasoning_budget_tokens=448,stream=False)
 body.update(options)
 t=time.monotonic()
 req=urllib.request.Request('http://127.0.0.1:%s/v1/chat/completions'%port,json.dumps(body,ensure_ascii=False).encode(),{'Content-Type':'application/json'})
 class Local(urllib.request.HTTPRedirectHandler):
  def redirect_request(self,*a):raise ValueError('redirect')
 opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),Local())
 with opener.open(req,timeout=timeout)as res:
  data=json.load(res)
 c=data['choices'][0];m=c['message'];u=data.get('usage',{})
 out=m.get('content') or ''
 reason=m.get('reasoning_content')or m.get('reasoning') or ''
 if '</think>' in out:
  pre,out=out.rsplit('</think>',1);reason=pre.replace('<think>','').strip()or reason
 tokens=(u.get('completion_tokens_details')or{}).get('reasoning_tokens')or 0
 return out.strip(),dict(ms=round(1000*(time.monotonic()-t)),think=bool(str(reason).strip()or tokens),chars=len(reason),rt=tokens,completion=u.get('completion_tokens'),prompt=u.get('prompt_tokens'),finish=c.get('finish_reason'),fields=sorted(m),model=data.get('model'))
if __name__=='__main__':
 for arm in sys.argv[1:]:
  try:
   o,info=ask(arm,[{'role':'user','content':'甲乙两辆车相向而行，甲每小时30公里，乙每小时60公里，相遇时甲比乙少走了18公里。两地相距多少公里？最终只输出距离数值。'}],1024)
   print(arm,info,'correct',o=='54',flush=True)
  except urllib.error.HTTPError as e:print(e.code,e.read()[:180],flush=True)
