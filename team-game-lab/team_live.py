"""One Ego Lite owner. Camera and model work share the same pair of pages."""
import base64
from concurrent.futures import ThreadPoolExecutor
import json
import math
import select
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import florr_status
import game_context
import team_hunt
import team_plan
import team_runtime
import team_vision
import florr_actor


def unaffected_plan(plan,alerts):
    """Only independent field objectives can survive a teammate's alert."""
    if not alerts: return plan
    roles=plan['roles']
    if (plan.get('strategy')!='solo' or not alerts.issubset(roles) or
            any(r['task'] not in ('play','wait') for r in roles.values()) or
            not any(k not in alerts and r['task']=='play' for k,r in roles.items())):
        return None
    return dict(plan,roles={k:(dict(task='wait',text='现场已变化，等待重评') if k in alerts else r)
                            for k,r in roles.items()})


def picture(img, fmt):
    import cv2
    ok, buf = cv2.imencode(fmt, img, [cv2.IMWRITE_JPEG_QUALITY, 65] if fmt=='.jpg' else [])
    return base64.b64encode(buf).decode() if ok else ''


def experience_width(img):
    """Locate the fill edge, including dimmed fills, ignoring the level text."""
    import cv2
    import numpy as np
    hsv=cv2.cvtColor(img[106:116,90:227],cv2.COLOR_BGR2HSV)
    mask=cv2.inRange(hsv,(30,85,140),(49,190,255))
    filled=np.flatnonzero((mask>0).sum(axis=0)>=3)
    return int(filled[-1]+1) if len(filled) else 0


def telemetry(path, state):
    import cv2
    if state != 'playing':
        return {}
    img = cv2.imread(path)
    width = experience_width(img)
    return dict(hud=picture(img[60:122,15:242],'.png'),
                scene=picture(cv2.resize(img,(256,158),interpolation=cv2.INTER_AREA),'.jpg'),
                xp=width)


def can_continue(plan,frames):
    """Only an uninterrupted gameplay objective can span two planning frames."""
    return bool(plan and frames and set(plan['roles'])==set(frames) and
                all(plan['roles'][k]['task']=='play' and
                    florr_status.classify(path)=='playing' for k,path in frames.items()))


class Cancelled(Exception):
    pass


class RecoveryRequired(Exception):
    pass


class ModalWait(Exception):
    """Leave the worker context before waiting for a fresh screen."""


class Live:
    def __init__(self, monitor, move, start, roster):
        self.roster = roster
        self.camera = monitor
        self.move = move
        self.start = start
        self.io = threading.Lock()
        self.cancel = threading.Event()
        self.thread = None
        self.phase = '只读监控'
        self.workers = {}
        self.reset()

    def reset(self):
        self.stats = {k:dict(attacks=0,moves=0,calls=0) for k in self.roster}
        self.context = game_context.GameContext('florr')
        self.baseline = {}
        self.feedback = {}
        self.receipts = {}
        self.pending = {}
        self.pointers = getattr(self,'pointers',{})
        # Retain the last acknowledged cursor on a short watcher reload.
        if not self.pointers:
            path=Path.home()/'.dsh/team-game/logs/actor-turns.jsonl'
            try:
                for line in reversed(path.read_text().splitlines()):
                    row=json.loads(line)
                    if time.time()-row['time']>1800:break
                    if row.get('game')!='florr':continue
                    for k,point in row.get('pointers',{}).items():
                        if k in self.roster:
                            self.pointers.setdefault(k,point)
                    for k,v in row.get('inputs',{}).items():
                        if k in self.roster and isinstance(v,dict) and 'cursor' in v:
                            self.pointers.setdefault(k,v['cursor'])
                    if len(self.pointers)==len(self.roster):break
            except (OSError,ValueError,TypeError,KeyError):
                pass
        self.continued=set()
        self.blocked = ()
        self.repeats = 0
        self.cooldown = 0
        self.alert = threading.Event()
        self.monitor_only = False
        self.plans = 0
        self.guide = {}
        self.resource_wait = ''
        self.basis = ''
        self.deep = False
        self.guide_sent = False
        self.choice = 0
        self.strategy = None
        self.started = None

    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def guard(self):
        if self.cancel.is_set():
            raise Cancelled()

    def avoid_contact(self,paths,states):
        # The monitor only observes. Inference and input belong to the actor thread.
        if (not self.running() or not self.workers or self.monitor_only or self.resource_wait
                or self.cancel.is_set() or set(states)!=set(self.roster)
                or any(v!='playing' for v in states.values())):
            return
        import actor_priority, cv2
        for k,path in paths.items():
            frame=cv2.imread(str(path))
            if frame is None: continue
            risk=florr_actor.field_risk(frame)
            if actor_priority.danger('florr',risk,self.stats[k].get('_risk')):
                self.alert.set()

    def read(self):
        with self.io:
            paths = self.camera.read()
            states = dict(self.camera.states)
            self.avoid_contact(paths,states)
            players = {k:dict({key:val for key,val in self.stats[k].items() if not key.startswith("_")}, **telemetry(paths[k], states[k])) for k in self.roster}
            for k,player in players.items():
                self.stats[k]['xp'] = player.get('xp')
                if k in self.feedback:
                    player['dialog'] = self.feedback[k]
                if player.get('xp') is not None:
                    player['delta'] = player['xp']-self.baseline.setdefault(k,player['xp'])
                else:
                    self.baseline.pop(k,None)
            views = team_hunt.match(paths) if len(paths)==2 and all(v=='playing' for v in states.values()) else None
            distance = round(math.hypot(*views['A']['delta'])) if views else None
        return dict(roles=len(self.roster),states=states,updated=int(time.time()),players=players,distance=distance,
                    hunting=self.running(),phase=self.phase,workers=self.workers,plans=self.plans,
                    strategy=self.strategy,started=self.started,
                    resourceWait=self.resource_wait,basis=self.basis,deep=self.deep,
                    choice=self.choice,guide=self.guide.get('source') if self.guide_sent else None)

    def begin(self):
        if self.running():
            return
        self.reset()
        self.cancel.clear()
        self.started = int(time.time())
        self.phase = '正在分配两个 Lumine2 进程'
        self.thread = threading.Thread(target=self.play,daemon=True)
        self.thread.start()

    def check_screen(self, states):
        signature = tuple(sorted(states.items()))
        if not signature or ('afk' not in states.values() and any(v not in ('offline','lost') for v in states.values())):
            self.blocked = ()
            self.repeats = self.cooldown = 0
            return
        if signature != self.blocked:
            self.blocked = signature
            self.repeats = self.cooldown = 0
        self.repeats += 1
        if self.repeats > 3 or 'afk' in states.values():
            self.repeats = 0
            self.cooldown = min(600, self.cooldown * 2 or 120)
            raise ModalWait()

    def wait_screen(self):
        self.pending.clear()
        self.receipts.clear()
        self.phase = f'全员断线或等待验证，已释放推理进程，最多等待 {self.cooldown} 秒'
        if any(v=='afk' for _,v in self.blocked):
            self.phase = '等待验证界面变化，已释放推理进程'
        team_vision.log(dict(game='florr',blocked=dict(self.blocked),cooldown=self.cooldown))
        # The read-only UI already refreshes camera.states every two seconds.
        # Do not request extra browser captures or reload a model for an AFK check.
        deadline = time.monotonic() + self.cooldown
        while not self.cancel.wait(10):
            with self.io:
                if tuple(sorted(self.camera.states.items())) != self.blocked:
                    return
            if time.monotonic() >= deadline and not any(v=='afk' for _,v in self.blocked):
                return

    def continue_defeat(self,frames,plan):
        if not self.start:
            return False
        slots=[k for k,r in plan['roles'].items() if r['task']=='recover'
               and k not in self.continued and florr_actor.defeat_control(frames[k])]
        if not slots:
            return False
        with self.io:
            self.guard()
            team_runtime.check_memory()
            self.continued.update(slots)
            self.start(slots,reconnect='continue')
            for k in slots:
                self.pointers.pop(k,None)
                self.stats[k].pop('_scene',None)
                self.stats[k].pop('_heading',None)
                # A confirmed defeat has its own lobby entry. Preserve the
                # disconnect cooldown even if defeat follows recovery immediately.
                self.camera.attempted.discard(k)
                self.pending.pop(k,None)
                self.receipts.pop(k,None)
                self.feedback[k]='阵亡后已点继续，等待确认'
        team_vision.log(dict(game='florr',continued=slots))
        return True

    def needs_recovery(self,states):
        return bool(self.start and states and set(states)==set(self.roster)
                    and all(v in ('offline','lost','lobby','playing') for v in states.values())
                    and any(v in ('offline','lost','lobby') for v in states.values()))

    def recover(self):
        self.phase='正在复核断线提示和游客大厅'
        self.pending.clear()
        self.receipts.clear()
        # Keep the read-only UI and pause command responsive during model calls.
        with tempfile.TemporaryDirectory() as folder:
            def capture():
                with self.io:
                    self.guard()
                    frames=self.camera.read()
                    copies={}
                    for k,path in frames.items():
                        dst=Path(folder)/(k+'.png')
                        dst.write_bytes(Path(path).read_bytes())
                        copies[k]=str(dst)
                    return copies

            def safe_start(slots,reconnect=False):
                with self.io:
                    self.guard()
                    team_runtime.check_memory()
                    self.start(slots,reconnect=reconnect)
                    for k in slots:
                        self.pointers.pop(k,None)
                        self.stats[k].pop('_scene',None)
                        self.baseline.pop(k,None)

            monitor=florr_status.Monitor(capture,safe_start)
            with self.io:
                monitor.attempted=set(self.camera.attempted)
                monitor.recovered=set(self.camera.recovered)
            try:
                monitor.check()
                self.feedback.update(monitor.feedback)
                self.context=game_context.GameContext('florr')
                team_vision.log(dict(game='florr',recovery='checked',states=monitor.states))
            finally:
                with self.io:
                    self.camera.attempted.update(monitor.attempted)
                    self.camera.recovered.update(monitor.recovered)

    def wait_reentry(self, reason):
        # Reuse the read-only UI feed, without another click or model session.
        self.phase=str(reason)
        self.monitor_only=True
        try:
            while not self.cancel.wait(2):
                with self.io:
                    states=dict(self.camera.states)
                if set(states)!=set(self.roster):
                    continue
                if all(v=='playing' for v in states.values()):
                    self.context=game_context.GameContext('florr')
                    florr_status.publish(states,'已确认延迟重进')
                    return
                if set(states.values()) <= {'offline','lost','playing'}:
                    # The normal recovery path must still verify the outage.
                    return
        finally:
            self.monitor_only=False

    def play(self):
        while not self.cancel.is_set():
            try:
                team_runtime.check_memory()
                self.resource_wait=''
                try:
                    self._play_session()
                    return
                except RecoveryRequired:
                    try:
                        self.recover()
                    except florr_status.ReentryPending as exc:
                        self.wait_reentry(exc)
            except Cancelled:
                break
            except florr_status.Stopped as exc:
                if 'afk' in self.camera.states.values():
                    self.phase='验证期间停止输入，等待页面变化'
                    self.cancel.wait(3)
                    continue
                self.phase=str(exc)
                return
            except (OSError,ValueError,KeyError,subprocess.SubprocessError) as exc:
                self.phase='重连未确认 · '+type(exc).__name__
                return
            except ModalWait:
                try:
                    self.monitor_only = True
                    self.wait_screen()
                except Exception as exc:
                    self.phase = '监控中断 · '+str(exc)[:100]
                    return
                finally:
                    self.monitor_only = False
            except team_runtime.ResourceBusy as exc:
                self.resource_wait=str(exc)
                self.phase=str(exc)+' · 10 秒后复查'
                self.pending.clear()
                self.receipts.clear()
                for stats in self.stats.values():
                    stats.pop('_scene',None)
                self.cancel.wait(10)
            except RuntimeError as exc:
                self.phase='重连停止 · '+str(exc)[:100]
                return
        self.resource_wait=''
        self.phase='挂机已停止，继续监控'

    def _play_session(self):
        try:
            self.phase = '读取 Florr 训练场攻略'
            reader = team_plan.qwen.BackgroundGuide(team_plan.live_guide)
            self.guard()
            with self.io:
                states = dict(self.camera.states)
            if self.needs_recovery(states):
                raise RecoveryRequired()
            if 'afk' in states.values():
                self.check_screen(states)
            with tempfile.TemporaryDirectory() as folder, team_runtime.session(self.roster,compact=True) as workers:
                self.workers = workers
                def capture(prefix="check"):
                    with self.io:
                        self.guard()
                        frames = self.camera.read()
                        # Keep inference files immutable while the UI takes newer pictures.
                        copies = {}
                        for k,path in frames.items():
                            dest = Path(folder)/(prefix+k+'.png')
                            dest.write_bytes(Path(path).read_bytes())
                            copies[k] = str(dest)
                        return copies

                def move(actions,sizes):
                    with self.io:
                        self.guard()
                        safe={k:a for k,a in actions.items()
                              if a.get('cursor')==self.pointers.get(k)}
                        return self.move(safe,sizes) if safe else {}

                plan = None
                while not self.cancel.is_set():
                    team_runtime.check_memory()
                    self.phase = 'Qwen 读取各角色画面与提示'
                    frames = capture('plan')
                    states={k:florr_status.classify(path) for k,path in frames.items()}
                    self.continued.difference_update(k for k,v in states.items() if v=='playing')
                    if self.needs_recovery(states):
                        raise RecoveryRequired()
                    self.check_screen(states)
                    latest = reader.read('florr',ttl=180 if self.guide else 45)
                    if latest and latest!=self.guide:
                        self.guide=latest
                        team_vision.log(dict(game='florr',sources=latest['source'],hits=len(latest['notes'])))
                    # One planner per game. Keep each local actor working on fresh
                    # observations while the next strategy is in flight.
                    try:
                        with ThreadPoolExecutor(max_workers=1) as planner:
                            started = time.monotonic()
                            context=self.context.payload()
                            def timed_plan():
                                begin=time.monotonic()
                                decision=team_plan.live_decision(frames,self.guide,context)
                                return decision,round(time.monotonic()-begin,2)
                            pending=planner.submit(timed_plan)
                            alerts=set()
                            # Run each field objective once, during the next visual scan.
                            # The actor checks every slot against current and pre-input frames.
                            if plan is not None:
                                current = capture('actor')
                                report = florr_actor.turn(self,current,plan,capture,move)
                                alerts.update(report.get('urgent') or {})
                                self.context.remember(report)
                                self.guard()
                                # Re-evaluate only uninterrupted field play. Never queue
                                # another strategy request or replay a prior packet.
                                if (not pending.done() and time.monotonic()-started<7
                                        and can_continue(plan,current)
                                        and all(r.get('intent') in ('fight','escape','travel') for r in plan['roles'].values())
                                        and any(v.get('_risk',{}).get('bars') for v in self.stats.values())):
                                    team_runtime.check_memory()
                                    newer=capture('follow')
                                    if not pending.done() and can_continue(plan,newer):
                                        follow=florr_actor.turn(self,newer,plan,capture,move)
                                        alerts.update(follow.get('urgent') or {})
                                        self.context.remember(follow)
                                        self.guard()
                                plan = None
                            # Reuse the same workers while Qwen is outstanding.
                            # Only fresh, confirmed field frames can trigger local inference.
                            while not pending.done() and not self.cancel.is_set():
                                if not self.alert.wait(.2): continue
                                self.alert.clear()
                                scene=capture('alert')
                                if not all(florr_status.classify(f)=='playing' for f in scene.values()):
                                    continue
                                import actor_priority, cv2
                                local={}
                                for k,f in scene.items():
                                    frame=cv2.imread(str(f))
                                    if frame is None: continue
                                    reasons=actor_priority.danger('florr',florr_actor.field_risk(frame),self.stats[k].get('_risk'))
                                    if reasons: local[k]=actor_priority.local_goal(reasons)
                                if local:
                                    team_runtime.check_memory()
                                    roles={k:local.get(k,dict(task='wait',text='等待本轮规划')) for k in scene}
                                    urgent=dict(roles=roles,strategy='solo',brief='Lumine2 现场判断',guide=0)
                                    alerts.update(local)
                                    self.context.remember(florr_actor.turn(self,scene,urgent,capture,move))
                            plan,decision_seconds = pending.result()
                    except (ValueError,KeyError,TypeError,OSError) as exc:
                        plan = None
                        self.phase='规划未完成，等待新画面 · '+type(exc).__name__
                        team_vision.log(dict(game='florr',error=self.phase))
                        self.cancel.wait(1.5)
                        continue
                    self.guard()
                    self.plans += 1
                    safe_plan=unaffected_plan(plan,alerts)
                    team_vision.log(dict(game='florr',plannerSeconds=round(time.monotonic()-started,2),
                                         kbVersion=plan.get('kbVersion'),discardedForAlert=safe_plan is None,alertSlots=sorted(alerts),decisionSeconds=decision_seconds,plannedRoles={k:{f:v.get(f) for f in ('task','intent','text','focus','node','verify','fallback')} for k,v in plan['roles'].items()},
                                         guideChoice=plan['guide'],basis=plan.get('basis'),deep=plan.get('deep'),brief=plan['brief'][:120]))
                    plan=safe_plan
                    if plan is None: continue
                    self.guide_sent = bool(self.guide)
                    self.choice = plan['guide']
                    self.deep = plan.get('deep',False)
                    self.basis = str(plan.get('basis',''))[:140]
                    if self.choice:
                        note=self.guide['notes'][self.choice-1]
                        for role in plan['roles'].values():
                            if role['task']=='play':
                                role['guideNote']=note
                    if any(r['task'] not in ('play','wait') for r in plan['roles'].values()):
                        if self.continue_defeat(frames,plan):
                            plan=None
                            self.cancel.wait(2)
                            continue
                        for k in self.continued:
                            if plan['roles'][k]['task']=='recover':
                                plan['roles'][k]=dict(task='wait',text='等待复活确认')
                        # Revalidate a menu action before starting another decision.
                        report = florr_actor.turn(self,capture('actor'),plan,capture,move)
                        self.context.remember(report)
                        plan = None
                    self.cancel.wait(.05)
        except (team_runtime.ResourceBusy, ModalWait, RecoveryRequired):
            raise
        except Cancelled:
            pass
        except florr_status.Stopped as exc:
            self.phase = str(exc)
        except Exception as exc:
            self.phase = '挂机停止 · '+str(exc)[:100]
        finally:
            self.workers = {}
            if self.cancel.is_set():
                self.phase = '挂机已停止，继续监控'

    def run(self):
        try:
            while True:
                print(json.dumps(self.read()),flush=True)
                if select.select([sys.stdin],[],[],6 if self.monitor_only or self.resource_wait else (1 if self.workers else 2))[0]:
                    command = sys.stdin.readline()
                    if not command:
                        break
                    if command.strip()=='hunt':
                        self.begin()
                    elif command.strip()=='pause':
                        self.phase = '正在停止挂机'
                        self.cancel.set()
        finally:
            self.cancel.set()
            if self.thread:
                self.thread.join(3)
