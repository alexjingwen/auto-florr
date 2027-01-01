"""One local completion at a time. The only persisted outputs are classes, ids and timings."""
import time,json,urllib.request,hashlib
from pathlib import Path
LANES={"35":(11439,"qwen4-35b-a3b"),"flash":(8090,"qwen3.8-flash-next")}
def fmt(x):return json.dumps(x,ensure_ascii=False,separators=(',',':'),allow_nan=False)
def run(arm,messages,idx,limit=60):
 port,name=LANES[arm]
 body=dict(model=name,messages=messages,temperature=0,stream=False,max_tokens=limit,chat_template_kwargs=dict(enable_thinking=False))
 req=urllib.request.Request('http://127.0.0.1:%s/v1/chat/completions'%port,fmt(body).encode(),{'Content-Type':'application/json'})
 class Local(urllib.request.HTTPRedirectHandler):
  def redirect_request(self,*a):raise ValueError("unexpected redirect")
 opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),Local())
 start=time.monotonic();v=json.loads(opener.open(req,timeout=42).read())
 elapsed=round((time.monotonic()-start)*1e3,1)
 m=v['choices'][0]['message']
 a=(m.get('content')or'').split('</think>')[-1].strip()
 info=dict(arm=arm,id=idx,ms=elapsed,hash=hashlib.sha256(fmt(messages).encode()).hexdigest()[:16],tokens=v.get("usage",{}).get("completion_tokens"),hidden=bool(m.get('reasoning_content')),finished=v['choices'][0].get('finish_reason'))
 return a,info
