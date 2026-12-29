"""Independent, bounded Ego Lite rounds. No desktop input or shared rotation file."""
import json
import os
import signal
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

import ego_driver
import florr_status
import game_context
from compact_act_server import resource_issue
from webgames import BUILTIN

GAMES = {g["id"]: g for g in BUILTIN if g["id"] in ego_driver.LOCAL}
GAMES = {'minecraft':dict(name='Minecraft',steps=3), **GAMES}
LIMIT = 3
TERMINAL = {"failed", "stopped"}
MC_RETRY_DELAYS = (10, 30, 60)


class BackgroundGames:
    def __init__(self, python, script, cwd, env, delay=4, *, checkpoint=None):
        self.command = [str(python), str(script), "play"]
        self.cwd, self.env, self.delay = cwd, env, delay
        self.lock = threading.Condition()
        self.jobs = {}
        self.mc_port = 25565
        self._pending_mc = None
        self.closed = False
        self.watcher = self.latest = self.watch_thread = None
        self.watch_error = ''
        self.stopping = False
        self.watch_roles = 2
        self.checkpoint = Path(checkpoint) if checkpoint else None
        self._restore_mc()

    def _restore_mc(self):
        """Only restore counters. Starting any process requires a fresh user action."""
        if not self.checkpoint:
            return
        try:
            saved = json.loads(self.checkpoint.read_bytes())
            limits = dict(roles=(1, 6), steps=(1, 100), port=(1, 65535),
                          rounds=(0, 2**63-1), inputs=(0, 2**63-1))
            if not isinstance(saved, dict) or saved.get("version") != 1:
                return
            if any(type(saved.get(k)) is not int or not lo <= saved[k] <= hi
                   for k, (lo, hi) in limits.items()):
                return
            self.jobs["minecraft"] = dict(
                game="minecraft", name="Minecraft", id=uuid.uuid4().hex,
                state="stopped", started=None, result=None, _port=saved["port"],
                error="已保存上次计数，续跑将重新观测现场", _proc=None, _thread=None,
                **{k: saved[k] for k in ("roles", "steps", "rounds", "inputs")})
        except (OSError, ValueError):
            return

    def _save_mc(self, job):
        if not self.checkpoint or job["game"] != "minecraft":
            return
        tmp = None
        try:
            data = {k: job[k] for k in ("roles", "steps", "rounds", "inputs")}
            data.update(version=1, port=job["_port"])
            with tempfile.NamedTemporaryFile(dir=self.checkpoint.parent, delete=False) as out:
                tmp = Path(out.name)
                out.write(json.dumps(data).encode())
            tmp.replace(self.checkpoint)
            job.pop("saveError", None)
        except OSError:
            job["saveError"] = "无法保存任务进度，本次计数仅保留在内存中"
            if tmp:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    def _start_error(self, data, port):
        """Validate under the job lock, including both sides of MC server startup."""
        key = data["game"]
        job = self.jobs.get(key)
        retry = data["action"] == "retry"
        if self.closed:
            return "正在退出"
        if key == "minecraft":
            # 首次启动没有 ID；清零或续跑必须基于用户实际看到的记录。
            if (job["id"] if job else None) != data.get("id") or (retry and not job):
                return "任务已变更，请刷新"
            if retry and port != job["_port"]:
                return "本地端口已更换，请切回原端口或新开任务"
        if job and job["state"] not in TERMINAL:
            return "该游戏已在队列中"
        if sum(j["state"] not in TERMINAL for j in self.jobs.values()) >= LIMIT:
            return f"最多同时挂 {LIMIT} 款，请先停止一款"
        if not retry:
            roles = data.get("roles", 1)
            if type(roles) is not int or not 1 <= roles <= 6:
                return "角色数应为 1–6"
            steps = data.get("steps", GAMES[key]["steps"])
            if type(steps) is not int or not 1 <= steps <= 100:
                return "步数需为 1–100 的整数"
        return ""

    def prepare_mc_start(self, data, port):
        """Reserve a single launch without holding the job lock while starting Java."""
        with self.lock:
            if self._pending_mc is not None:
                return None, "正在启动并行 Minecraft"
            error = self._start_error(data, port)
            if error:
                return None, error
            self._pending_mc = dict(port=port)
            return self._pending_mc, ""

    def release_mc_start(self, ticket):
        with self.lock:
            if self._pending_mc is ticket:
                self._pending_mc = None

    def _monitor(self):
        worker = self.watcher
        if worker is None:
            return
        try:
            for line in worker.stdout:
                update = json.loads(line)
                with self.lock:
                    if update.get('error'):
                        self.watch_error = update['error']
                    else:
                        self.latest = update
            worker.wait()
        except (ValueError, OSError) as exc:
            with self.lock:
                self.watch_error = str(exc)[:120]
        finally:
            worker.stdout.close()
            with self.lock:
                if not worker.stdin.closed:
                    worker.stdin.close()
                if not self.stopping and not self.watch_error:
                    self.watch_error = '监控进程退出，请检查 Ego Lite 和 OpenCV'
                self.watcher = None
                self.stopping = False

    def _start_watch(self,roles=2):
        if self.watcher:
            return dict(ok=False,error='已有监控任务')
        python = Path.home()/'modelscope-env/bin/python'
        script = Path(self.command[1]).with_name('team_ego.py')
        if not python.exists() or not script.exists() or not ego_driver.available():
            return dict(ok=False,error='未找到监控脚本、OpenCV 环境或 Ego Lite')
        try:
            self.watcher = subprocess.Popen([str(python),str(script),'--watch','--roles',str(roles)],
                cwd=self.cwd,env=self.env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                text=True,start_new_session=True)
        except OSError as exc:
            return dict(ok=False,error=str(exc)[:120])
        self.watch_roles = roles
        self.latest = None
        self.watch_error = ''
        self.watch_thread = threading.Thread(target=self._monitor,daemon=True)
        self.watch_thread.start()
        return dict(ok=True)

    def _stop_watch(self):
        if self.watcher and not self.stopping:
            self.stopping = True
            self.watcher.stdin.close()

    def _florr(self):
        data = self.latest
        if not self.watcher:
            saved = florr_status.snapshot()
            if saved and (not data or saved['updated'] > data['updated']):
                data = saved
        info = dict(data or dict(states={},updated=0))
        if self.watch_error:
            mode, msg = 'error', self.watch_error
        elif self.stopping:
            mode, msg = 'stopping', '正在交还两个游戏页面'
        elif not self.watcher:
            mode, msg = 'off', info.get('message','监控已停止')
        elif not data:
            mode, msg = 'starting', '正在连接 Florr 各角色页面'
        elif time.time()-data['updated'] > 15:
            mode, msg = 'stale', '超过 15 秒未收到新画面'
        else:
            mode, msg = 'live', info.get('phase','只读监控')
        if mode in ('off','error'):
            info.update(hunting=False,workers={},players={})
        return dict(info, mode=mode, roles=self.watch_roles, message=msg)

    def snapshot(self):
        with self.lock:
            jobs = [{k: v for k, v in j.items() if not k.startswith("_")}
                    for j in self.jobs.values()]
            return dict(limit=LIMIT, jobs=jobs, florr=self._florr(), mcStarting=self._pending_mc is not None, games=[
                dict(id=k, name=g["name"], steps=g["steps"]) for k, g in GAMES.items()])

    def control(self, data, *, mc_ticket=None):
        if not isinstance(data, dict):
            return dict(ok=False, error="请求格式无效")
        action, key = data.get("action"), data.get("game")
        with self.lock:
            if self.closed:
                return dict(ok=False, error="正在退出")
            roles = data.get('roles',self.watch_roles)
            if action in ('watchFlorr','huntFlorr'):
                if type(roles)!=int or not 2<=roles<=6:
                    return dict(ok=False,error='Florr 需要 2–6 个角色')
                if self.watcher and roles!=self.watch_roles:
                    return dict(ok=False,error='更改角色数前请停止当前监控')
            if action in ('huntFlorr','pauseFlorr'):
                if self.stopping:
                    return dict(ok=False,error='正在交还游戏页面')
                if not self.watcher:
                    if action=='pauseFlorr':
                        return dict(ok=True)
                    result = self._start_watch(roles)
                    if not result['ok']:
                        return result
                try:
                    self.watcher.stdin.write('hunt\n' if action=='huntFlorr' else 'pause\n')
                    self.watcher.stdin.flush()
                except (OSError,ValueError):
                    return dict(ok=False,error='监控连接已中断')
                return dict(ok=True)
            if action == 'watchFlorr':
                return self._start_watch(roles)
            if action in ('unwatchFlorr','stopAll'):
                self._stop_watch()
                if action == 'unwatchFlorr':
                    return dict(ok=True)
            if action == "stopAll":
                self._pending_mc = None
                for j in self.jobs.values():
                    self._stop(j)
                return dict(ok=True)
            if not isinstance(key, str) or key not in GAMES:
                return dict(ok=False, error="未支持的并行游戏")
            j = self.jobs.get(key)
            retry = action == "retry" and key == "minecraft"
            if action == "start" or retry:
                if key == "minecraft" and self._pending_mc is not mc_ticket:
                    return dict(ok=False, error="启动已取消或任务已变更，请刷新")
                port = mc_ticket["port"] if mc_ticket else self.mc_port
                reason = self._start_error(data, port)
                if reason:
                    return dict(ok=False, error=reason)
                if key!="minecraft" and not ego_driver.available():
                    return dict(ok=False, error="找不到 Ego Lite")
                if key == "minecraft":
                    self.mc_port = port
                roles = j["roles"] if retry else data.get("roles", 1)
                default_steps = GAMES[key]["steps"] if roles == 1 or key == "minecraft" else 5
                steps = j["steps"] if retry else data.get("steps", default_steps)
                # Manual continuation invalidates old UI commands and plans.
                rounds, inputs = (j["rounds"], j["inputs"]) if retry else (0, 0)
                j = dict(game=key, roles=roles, id=uuid.uuid4().hex, name=GAMES[key]["name"],
                         state="waiting", rounds=rounds, steps=steps, inputs=inputs, result=None,
                         started=time.time(), error="", _proc=None, _pause=False)
                j["_context"] = game_context.GameContext(key)
                j["_port"] = self.mc_port
                j["_thread"] = threading.Thread(target=self._loop, args=(j,), daemon=True)
                self.jobs[key] = j
                self._save_mc(j)
                j["_thread"].start()
                return dict(ok=True, id=j["id"])
            if not j or j["id"] != data.get("id"):
                return dict(ok=False, error="任务已变更，请刷新")
            if action == "stop":
                self._stop(j)
            elif action == "dismiss" and j["state"] in TERMINAL:
                if self.checkpoint and key == "minecraft":
                    try:
                        self.checkpoint.unlink(missing_ok=True)
                    except OSError:
                        return dict(ok=False, error="无法移除本地进度记录")
                del self.jobs[key]
            elif action in ("pause", "resume") and j["state"] not in TERMINAL | {"stopping"}:
                j["_pause"] = action == "pause"
                if j["_proc"] is not None:
                    j["state"] = "pausing" if j["_pause"] else "running"
                else:
                    j["state"] = "paused" if j["_pause"] else "waiting"
                self.lock.notify_all()
            else:
                return dict(ok=False, error="当前状态不可操作")
            return dict(ok=True)

    def minecraft_active(self):
        with self.lock:
            state = self.jobs.get("minecraft", {}).get("state", "stopped")
            return self._pending_mc is not None or state not in TERMINAL

    def _stop(self, job):
        if job["state"] in TERMINAL | {"stopping"}:
            return
        job["state"] = "stopping"
        proc = job["_proc"]
        if proc is not None and proc.poll() is None:
            # Let autoplay.py finish its own browser space before forcing exit.
            proc.terminate()
            timer = threading.Timer(16, self._kill, args=(proc,))
            timer.daemon = True
            timer.start()
        self.lock.notify_all()

    @staticmethod
    def _kill(proc):
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def _resource_wait(self,j,reason):
        j.update(state='paused' if j['_pause'] else 'resource',error=reason+' · 10 秒后复查')
        self.lock.wait_for(lambda: j['_pause'] or j['state']=='stopping',10)

    def _loop(self, j):
        timeouts = 0
        cmd = self.command + [j["game"], "--steps", str(j["steps"])]
        if j['game']=='minecraft':
            cmd = [self.command[0],str(Path(self.command[1]).with_name('team_mc.py')),
                   '--roles',str(j['roles']),'--steps',str(j['steps']),'--port',str(j['_port'])]
        elif j["roles"] > 1:
            cmd = [self.command[0], str(Path(self.command[1]).with_name('team_web.py')), j['game'],
                   '--roles', str(j['roles']), '--steps', str(j['steps'])]
        try:
            while True:
                reason=resource_issue()
                with self.lock:
                    self.lock.wait_for(lambda: not j["_pause"] or j["state"] == "stopping")
                    if j["state"] == "stopping":
                        break
                    if reason:
                        self._resource_wait(j,reason)
                        continue
                    j['error']=''
                    proc = subprocess.Popen(cmd, cwd=self.cwd, env=j["_context"].environment(self.env),
                        start_new_session=True, stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT, text=True)
                    j.update(_proc=proc, state="running")
                output, _ = proc.communicate()
                with self.lock:
                    j["_proc"] = None
                    if j["state"] == "stopping":
                        break
                    result = next((line[len(ego_driver.PREFIX):] for line in output.splitlines()
                                   if line.startswith(ego_driver.PREFIX)), "")
                    if proc.returncode or not result:
                        blocked=next((s for s in output.splitlines() if s.startswith('[error] 资源等待 · ')),None)
                        if blocked:
                            self._resource_wait(j,blocked[8:][:120])
                            continue
                        errors = [s for s in output.splitlines() if s.startswith("[error]")]
                        j["error"] = errors[-1][:140] if errors else "未收到本局结果"
                        # Start a new observation, never replay a timed-out input.
                        # Accept the previous worker's exact timeout message too.
                        if (j["game"] == "minecraft" and proc.returncode == 1 and not result
                                and len(errors) == 1 and (errors[0] == "[error] timed out"
                                    or errors[0].startswith("[error] TimeoutError: "))
                                and timeouts < len(MC_RETRY_DELAYS)):
                            delay = MC_RETRY_DELAYS[timeouts]
                            timeouts += 1
                            j.update(state="paused" if j["_pause"] else "waiting",
                                     error=f"本轮超时 · {delay} 秒后重新观测 ({timeouts}/{len(MC_RETRY_DELAYS)})")
                            self.lock.wait_for(lambda: j["_pause"] or j["state"] == "stopping", delay)
                            continue
                        break
                    score = json.loads(result)
                    if not isinstance(score, dict) or score.get("game") != j["game"]:
                        raise ValueError("回合结果不匹配")
                    count = score.get("inputs", 0)
                    if type(count) is not int or count < 0:
                        raise ValueError("回合输入计数无效")
                    timeouts = 0
                    j["_context"].remember(score)
                    j["inputs"] += count
                    j.update(rounds=j["rounds"] + 1, result=score,
                             state="paused" if j["_pause"] else "waiting")
                    self._save_mc(j)
                    self.lock.wait_for(lambda: j["_pause"] or j["state"] == "stopping", self.delay)
        except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
            j["error"] = str(exc)[:140]
        finally:
            with self.lock:
                j.update(_proc=None, state="stopped" if j["state"] == "stopping" else "failed")
                self.lock.notify_all()

    def shutdown(self):
        with self.lock:
            self.closed = True
            self._pending_mc = None
            self._stop_watch()
            threads = [self.watch_thread] if self.watch_thread else []
            for j in self.jobs.values():
                self._stop(j)
                if j["_thread"]:
                    threads.append(j["_thread"])
        deadline = time.monotonic() + 18
        for thread in threads:
            thread.join(max(0, deadline - time.monotonic()))
