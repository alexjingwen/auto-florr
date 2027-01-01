"""One resident model, reuse only on a fresh warm session. Keep all existing resource checks."""
from compact_act_server import resource_issue,gateway_load
import time,os,json
class Gate:
 def __init__(self):
  self.finished=0
 def wait(self):
  while True:
   # Read the runtime's standard warm/initial memory ceilings. Avoid repeated
   # cold starts while the same worker is still hot.
   warm=time.monotonic()-self.finished<3
   load=gateway_load()
   if not resource_issue(loading=not warm) and load is not None and load<.865:break
   time.sleep(4)
 def finish(self):
  self.finished=time.monotonic()
