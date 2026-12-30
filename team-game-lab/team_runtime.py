"""One local model process per active character, independent of game adapters."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, ExitStack
from contextvars import ContextVar, copy_context
import fcntl
import json
from pathlib import Path
import subprocess
import time

import models
import os
from compact_act_server import check_memory, ResourceBusy

BASE = 8909
_active = ContextVar('team_workers', default=None)


def action44_active(slot):
    workers = _active.get()
    return bool(workers and workers.get(slot, {}).get("action44"))


def action44_enabled():
    folder = Path.home()/".dsh/team-game/training/general44"
    return os.getenv("AUTOPLAY_GENERAL44") != "0" and (folder/"enabled").is_file() and all(
        (folder/name).is_file() for name in ("policy.safetensors", "extended.json",
            "visual_norm.safetensors", "balance_pan.npy"))


def parallel(slots, fn):
    with ThreadPoolExecutor(max_workers=len(slots)) as pool:
        jobs = {k: pool.submit(copy_context().run, fn, k) for k in slots}
        return {k: job.result() for k, job in jobs.items()}


def paired_button_paths(frame, raw_frame):
    """Accept an explicit capture and its sibling overlay, never infer a raw file."""
    if raw_frame is None:
        return None
    try:
        raw, marked = Path(raw_frame), Path(frame)
        if (raw.is_symlink() or marked.is_symlink() or raw.suffix!='.png'
                or raw.with_suffix('.pointer.png')!=marked):
            return None
        raw, marked = raw.resolve(strict=True), marked.resolve(strict=True)
        if (raw.is_file() and marked.is_file() and not raw.samefile(marked)
                and raw.with_suffix('.pointer.png')==marked):
            return [str(raw),str(marked)]
    except (OSError,ValueError,TypeError,RuntimeError):
        pass
    return None


def infer(slot, frame, prompt, *, adaptive=False, cursor=None, sampling=None, steering=None,
          button=False, raw_frame=None):
    workers = _active.get()
    if workers is None:
        port = BASE + 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'.index(slot)
    else:
        port = workers[slot]['port']
        if listener(port) != workers[slot]['pid']:
            raise RuntimeError(f'{slot} 的 Lumine2 进程已变化')
    url = f'http://127.0.0.1:{port}/act'
    if button:
        if not workers or not workers[slot].get('steering'):
            return {}
        frames=paired_button_paths(frame,raw_frame) or [str(Path(frame).resolve())]
        return models.decide_mlx(frames,prompt,endpoint=url,
                                 mode='Button226',timeout=15)
    if steering and workers and workers[slot].get('steering'):
        return models.decide_mlx([str(Path(frame).resolve())],
            json.dumps(dict(goal=prompt,**steering),ensure_ascii=False),endpoint=url,
            mode='Steering',timeout=45,max_tokens=48)
    if action44_active(slot) and sampling is None and not steering:
        paths = paired_button_paths(frame, raw_frame) if raw_frame else [str(Path(frame).resolve())]
        if not paths:
            raise ValueError("Invalid pointer view pair")
        return models.decide_mlx(paths,prompt,endpoint=url,mode="Action44",timeout=35)
    if cursor is not None:
        if not workers or not workers[slot].get('visual_memory'):
            raise RuntimeError('Visual memory requires an owned worker')
        return models.decide_mlx([str(Path(frame).resolve())],
            json.dumps(dict(goal=prompt,cursor=cursor)),endpoint=url,
            mode='VisualMemory',timeout=60)
    if sampling is not None:
        return models.decide_mlx([str(Path(frame).resolve())],prompt,endpoint=url,
                                 mode='Instant',timeout=35,temperature=sampling,max_tokens=48)
    return models.decide_mlx([str(Path(frame).resolve())], prompt, endpoint=url,
                             mode='Adaptive Thinking' if adaptive else 'Instant',
                             timeout=90 if adaptive else 35, temperature=.3 if adaptive else 0,
                             max_tokens=160 if adaptive else 96)


def listener(port):
    proc = subprocess.run(['lsof','-nP',f'-iTCP:{port}','-sTCP:LISTEN','-t'],
                          capture_output=True, text=True, timeout=5)
    if proc.returncode == 1 and not proc.stderr:
        return None
    pid = int(proc.stdout.strip())
    cmd = subprocess.check_output(['ps','-p',str(pid),'-o','command='], text=True)
    if 'act_server.py' not in cmd:
        raise RuntimeError(f'端口 {port} 已被其他服务占用')
    return pid


def stop_owned(proc):
    """Only reap children created by this session, never borrowed listeners."""
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


@contextmanager
def session(slots, *, compact=False, memory=None):
    if memory is not None:
        compact = True
    slots = tuple(slots)
    if not slots or len(set(slots)) != len(slots):
        raise ValueError('角色标识必须唯一')
    home = Path.home()
    root = home/'.dsh/team-game/lumine2'
    locks = home/'.dsh/team-game/worker-locks'
    locks.mkdir(parents=True, exist_ok=True)
    workers = {}
    with ExitStack() as stack:
        for slot in slots:
            for port in range(BASE, BASE+26):
                lock = (locks/str(port)).open('a')
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    lock.close()
                    continue
                stack.enter_context(lock)
                pid = listener(port)
                if compact and pid is not None:
                    # An existing worker may be full precision or belong to another task.
                    lock.close()
                    continue
                if pid is None:
                    check_memory(loading=True)
                    script = Path(__file__).resolve().with_name('compact_act_server.py') if compact else root/'act_server.py'
                    log = stack.enter_context((locks/f'{port}.log').open('ab'))
                    offset = log.tell()
                    proc = subprocess.Popen([home/'modelscope-env/bin/python', script,
                                             '--port',str(port),'--preload',
                                             *(['--owner',str(os.getpid())] if compact else []),
                                             *(['--memory',str(memory)] if memory else [])], cwd=root,
                                            stdout=log, stderr=subprocess.STDOUT)
                    stack.callback(stop_owned,proc)
                    deadline = time.monotonic()+60
                    while proc.poll() is None and time.monotonic() < deadline:
                        if listener(port) == proc.pid:
                            break
                        time.sleep(.5)
                    else:
                        with open(log.name,'rb') as errors:
                            errors.seek(max(offset,os.fstat(errors.fileno()).st_size-2048))
                            detail=errors.read()[-2048:].decode(errors='replace')
                        if '资源等待 · ' in detail:
                            raise ResourceBusy('资源等待 · '+detail.rsplit('资源等待 · ',1)[1].splitlines()[0][:85])
                        raise RuntimeError(f'Lumine2 启动失败，见 {log.name}')
                    pid = proc.pid
                health = models.http_json(f'http://127.0.0.1:{port}/', timeout=4)
                if not health.get('ok') or 'loaded' not in health or any(
                        w['pid'] == pid for w in workers.values()):
                    raise RuntimeError('需要独立的 Lumine2 进程')
                workers[slot] = dict(port=port,pid=pid)
                if compact:
                    workers[slot]['steering']=True
                    if action44_enabled():
                        workers[slot]['action44']=True
                if memory:
                    workers[slot]['visual_memory'] = True
                break
            else:
                raise RuntimeError('没有空闲的角色进程')
        token = _active.set(workers)
        try:
            yield workers
        finally:
            _active.reset(token)
