"""Job-owned, loopback-only Lumine2 worker with transient MLX quantization."""
import argparse
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time


class ResourceBusy(RuntimeError):
    pass


def gateway_load():
    """Optional local watchdog sample. Never reuse an old pre-restart reading."""
    path = Path.home()/'.ollama-token-gateway/logs/mem-watchdog.state.json'
    try:
        with path.open() as source:
            sample = json.loads(source.read(16384))
        age = time.time() - float(sample['heartbeat'])
        ratio = float(sample['raw_pct'])
        if 0 <= age <= 30 and math.isfinite(ratio) and 0 <= ratio <= 1:
            return ratio
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        pass
    return None


def resource_issue(*, loading=False):
    """Sample the filesystem used by the model, independent of launch cwd."""
    if sys.platform != 'darwin':
        return ''
    try:
        def read(*cmd):
            return subprocess.check_output(cmd,text=True,timeout=3)
        pressure=int(read('sysctl','-n','kern.memorystatus_vm_pressure_level'))
        available=int(re.search(r'(\d+)%',read('memory_pressure','-Q'))[1])
        usage=re.search(r'used\s*=\s*([\d.]+)([KMG])',read('sysctl','vm.swapusage'))
        swap=float(usage[1])*{'K':1/1024,'M':1,'G':1024}[usage[2]]
        disk=shutil.disk_usage(Path.home()).free/2**30
    except (OSError,ValueError,TypeError,subprocess.SubprocessError):
        return '无法读取资源状态'
    problems=[]
    load = gateway_load()
    # Leave extra headroom during transient quantization. Normal work may continue
    # above the admission threshold until it hits the running threshold.
    if load is not None and load >= (.82 if loading else .89):
        problems.append(f'设备内存已用 {load:.1%}')
    if pressure!=1: problems.append(f'内存压力 {pressure}')
    if available<13: problems.append(f'可用内存 {available}%')
    if swap>18360: problems.append(f'交换空间已用 {swap/1024:.1f} GiB')
    if disk<45: problems.append(f'磁盘剩余 {disk:.1f} GiB')
    return ' · '.join(problems)


def check_memory(*, loading=False):
    reason=resource_issue(loading=loading)
    if reason:
        raise ResourceBusy('资源等待 · '+reason)


def watch_parent(parent):
    import os
    while os.getppid()==parent and parent!=1:
        time.sleep(2)
    os._exit(0)


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('--port',required=True,type=int)
    cli.add_argument('--preload',action='store_true')
    cli.add_argument('--memory',type=Path)
    cli.add_argument('--owner',type=int)
    args = cli.parse_args()
    if args.owner:
        import threading
        threading.Thread(target=watch_parent,args=(args.owner,),daemon=True).start()
    import lumine_protocol
    sys.path.insert(0,str(Path.home()/'.dsh/team-game/lumine2'))
    import act_server as server
    lumine_protocol.install(server)
    import mlx.core as mx
    import mlx.nn as nn

    class Last(nn.Module):
        def __init__(self,head):
            super().__init__()
            self.head=head

        def __call__(self,x):
            return self.head(x[:,-1:,:])

    def prepare():
        # Wait without loading weights if another inference is using the memory.
        for attempt in range(16):
            try:
                check_memory(loading=True)
                break
            except RuntimeError:
                if attempt == 15:
                    raise
                time.sleep(2)
        mx.set_cache_limit(256*2**20)
        mx.set_memory_limit(13*2**30)
        server.load_model()
        lm=server.MODEL.language_model
        for layer in lm.model.layers:
            nn.quantize(layer,bits=4,group_size=64,class_predicate=lambda k,v:
                isinstance(v,nn.Linear) and v.weight.shape[-1]%64==0)
            mx.eval(layer.parameters())
        lm.lm_head=Last(nn.QuantizedLinear.from_linear(lm.lm_head,bits=8,group_size=64))
        server.MODEL.eval()
        mx.eval(server.MODEL.parameters())
        check_memory()
        print('MC 4bit ready',round(mx.get_peak_memory()/2**30,2),'GiB',flush=True)

    # Serialize the peak allocation during conversion across game processes.
    import fcntl
    with (Path.home()/'.dsh/team-game/worker-locks/compact-load').open('a') as gate:
        fcntl.flock(gate,fcntl.LOCK_EX)
        server.worker.submit(prepare).result()
    import action_memory
    server.worker.submit(action_memory.install,server,args.memory).result()
    import team_runtime
    if team_runtime.action44_enabled():
        from visual_policy44 import install
        install(server)
    server.ThreadingHTTPServer(('127.0.0.1',args.port),server.Handler).serve_forever()


if __name__=='__main__':
    main()
