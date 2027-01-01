"""Fresh loopback identity checks for the child already verified at startup."""
import os,time,http.client,json,secrets
def enabled():
 return os.getenv('AUTOPLAY_JOY_PERF')=='1'
def owner():
 return secrets.token_hex(16) if enabled() else ''
def matches(entry,legacy):
 proc=entry.get('_child');expected=entry.get('_identity')
 if not (expected and proc is not None):return legacy(entry['port'])==entry['pid']
 if proc.pid!=entry['pid'] or proc.poll() is not None:return False
 conn=http.client.HTTPConnection('127.0.0.1',entry['port'],timeout=1.5)
 try:
  conn.request('GET','/owner')
  r=conn.getresponse()
  return r.status==200 and r.read(128).decode('ascii')==expected and proc.poll()is None
 except (TimeoutError,OSError,http.client.HTTPException,ValueError):
  return False
 finally:conn.close()
def handler(base):
 identity=os.environ.pop('_JOY_CHILD_IDENTITY','')
 if not identity:return base
 class Owned(base):
  def do_GET(self):
   if self.path!='/owner':return super().do_GET()
   body=identity.encode('ascii')
   self.send_response(200)
   self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
  def log_message(self,fmt,*args):
   if self.path!='/owner':super().log_message(fmt,*args)
 return Owned
def trace(row):
 file=os.getenv('AUTOPLAY_JOY_PERF_TRACE')
 if not file:return
 try:
  with open(file,'a')as f:print(json.dumps(dict(t=time.time(),**row),separators=(',',':')),file=f)
 except OSError:pass
