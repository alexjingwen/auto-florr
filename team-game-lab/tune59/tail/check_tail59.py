"""Fresh local inferences across a shared-load handoff. No world is running here."""
import os,runpy,sys,threading,time
import flash59,think59
from pathlib import Path
os.umask(0o077)
def main():
    assert not Path('schema.jsonl').exists()
    host=flash59.Server('post')
    thread=threading.Thread(target=host.loop,daemon=True)
    thread.start()
    think59.ask=host.request
    try:
        host.wait()
        start=time.monotonic()
        for i in range(8):
            sys.argv=['schema.py','flash']
            runpy.run_path('schema.py',run_name='__main__')
            if i>=3 and host.epoch>=2:break
            if time.monotonic()-start>420:break
        assert host.epoch>=2
    finally:
        host.done.set()
        thread.join(timeout=15)
if __name__=='__main__':main()
