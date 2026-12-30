"""One bounded Florr decision using two existing Ego Lite spaces."""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import ego_driver
import team_motion
import team_plan
import team_runtime
import florr_status


def still_valid(before, current, actions):
    if not team_motion.paired(current):
        return False
    for k, action in actions.items():
        if action == 'wait':
            continue
        if (before[k]['size'] != current[k]['size'] or
                not team_motion.approaching((action['dx'], action['dy']), current[k])):
            return False
    return True


# Resolve both profile IDs at every round. Never fall back to the default profile.
PREPARE = """
const accounts = await profiles(), spaces = await listTaskSpaces();
const entries = (data.roster || ['A','B']).map(k => {
  const ids = accounts.filter(p => p.name === 'Florr '+k);
  const matches = spaces.filter(s => s.name === 'Duo '+k && s.profileId === ids[0]?.id);
  if(ids.length !== 1 || matches.length !== 1) {
    console.log('MISSING_ROLE '+k);
    throw Error('missing profile or space '+k);
  }
  if (data.ids && matches[0].id !== data.ids[k]) throw Error('space changed');
  const conflict = spaces.find(s => s.id !== matches[0].id && s.profileId === ids[0].id &&
    [s.name,...(s.recentTabTitles || [])].some(t => /florr[.]io/i.test(t)));
  if(conflict && !data.cleanup) {
    console.log('FLORR_BUSY '+k+' '+conflict.id);
    throw Error('duplicate Florr session');
  }
  return [k,matches[0]];
});
"""


def ego(body, payload):
    source = 'const data = ' + json.dumps(payload) + ';\n' + PREPARE + body
    proc = subprocess.run([ego_driver.EGO, 'nodejs'], input=source, text=True,
                          timeout=35, capture_output=True)
    reply = next((s for s in (proc.stdout+'\n'+proc.stderr).splitlines() if s.startswith('PAIR_OK')), None)
    for line in (proc.stdout+'\n'+proc.stderr).splitlines():
        if line.startswith('MISSING_ROLE '):
            k = line.split()[-1]
            raise RuntimeError(f'请准备独立配置 Florr {k} 和对应的 Duo {k} 空间，每个空间只打开一个 Florr 页面')
        if line.startswith('FLORR_BUSY '):
            _, slot, space = line.split()
            raise RuntimeError(f'Florr {slot} 已在空间 {space} 打开，先释放重复页面以免互踢')
    if proc.returncode or not reply:
        raise RuntimeError('Ego Lite 未确认操作，请检查两路专用配置、任务空间和页面状态')
    return json.loads(reply[8:]) if reply.startswith('PAIR_OK ') else None


OPEN = """
for (const [,s] of entries) {
  if(s.ownership !== (data.claim ? 'user' : 'agent')) throw Error('ownership changed');
}
const pages = [];
for (const [k,s] of entries) {
  const task = data.claim ? await claimTaskSpace(s.id) : await useTaskSpace(s.name);
  const page = task.page('p1');
  if ((await task.pages()).length !== 1 || new URL(await page.url()).origin !== 'https://florr.io')
    throw Error('unexpected game tab');
  await page.snapshot();
  const ready = await page.evaluate(() => location.origin === 'https://florr.io' &&
    !!document.querySelector('canvas') && !document.querySelector('input[type=password]') &&
    !Array.from(document.querySelectorAll('iframe')).some(f => {
      const rect = f.getBoundingClientRect();
      return rect.width > 1 || rect.height > 1;
    }));
  if(ready && await page.evaluate(()=>!!document.activeElement?.matches('input,textarea,[contenteditable=true]'))){
    if(data.watchCapture || data.engine) continue;
    throw Error('game page blocked');
  }
  if(!ready) throw Error('game page blocked');
  pages.push([k,page]);
}
"""

def recovery_points(frames,slots,reconnect):
    """Measure the only named control in each of two fresh game frames."""
    import cv2
    from florr_actor import named_control
    points={}
    if reconnect=='continue':
        from florr_actor import defeat_control
        if any(florr_status.classify(p)=='afk' for p in frames.values()):
            raise florr_status.Stopped('验证中，停止输入')
        for k in slots:
            button=defeat_control(frames[k])
            if not button:
                raise florr_status.Stopped('阵亡界面变化，取消继续')
            _,x,y,w,h=button
            height,width=cv2.imread(str(frames[k])).shape[:2]
            points[k]=[width,height,x+w//2,y+h//2]
        return points
    for k in slots:
        state=florr_status.classify(frames[k])
        image=cv2.imread(str(frames[k]))
        if state not in (('offline','lost') if reconnect else ('lobby',)):
            raise florr_status.Stopped('恢复画面已变化')
        if state=='offline' and not florr_status.idle_dialog(florr_status.read_disconnect(frames[k])):
            raise florr_status.Stopped('断线原因变化，已取消')
        button=named_control(image,'ack' if reconnect else 'enter',state,
                             '确定' if reconnect else '开始')
        if not button:
            raise florr_status.Stopped('未确认唯一恢复按钮')
        _,x,y,w,h=button
        points[k]=[image.shape[1],image.shape[0],x+w//2,y+h//2]
    return points


def checked_start(capture,dispatch,slots,reconnect=False):
    first=recovery_points(capture(),slots,reconnect)
    second=recovery_points(capture(),slots,reconnect)
    # Lobby animations can move the glyph by a pixel. Require a third frame
    # matching the second exactly before sending the only click.
    if reconnect is False and first!=second and first.keys()==second.keys() and all(
            first[k][:2]==second[k][:2] and all(abs(x-y)<=2 for x,y in zip(first[k][2:],second[k][2:]))
            for k in first):
        first,second=second,recovery_points(capture(),slots,reconnect)
    # The defeat banner settles by a pixel. Both centers remain inside the button.
    stable=(reconnect=='continue' and first.keys()==second.keys() and all(
        first[k][:2]==second[k][:2] and all(abs(x-y)<=2 for x,y in zip(first[k][2:],second[k][2:]))
        for k in first))
    if first!=second and not stable:
        raise florr_status.Stopped('恢复按钮变化，已取消')
    dispatch(second,reconnect)


START = """
for (const [k,page] of pages) {
  if(!Object.hasOwn(data.points,k)) continue;
  const [w,h] = await page.evaluate(()=>[innerWidth,innerHeight]);
  const [sw,sh,x,y]=data.points[k];
  if(w!==sw || h!==sh) throw Error('viewport changed');
  await page.mouse.click(x,y,{label:data.reconnect==='continue'?'阵亡后继续':data.reconnect?'确认断线提示':'游客重新入场'});
  await page.mouse.move(Math.floor(w/2),Math.floor(h/2),{label:'指针回到中央'});
}
console.log('PAIR_OK');
"""

NATIVE = """
const {gameInput}=await import(data.engine);
const received={};
await Promise.allSettled(pages.map(async ([k,page])=>{
  const cmd=data.actions[k];
  if(!cmd) return;
  const [w,h]=await page.evaluate(()=>[innerWidth,innerHeight]);
  if(w!==data.sizes[k][0] || h!==data.sizes[k][1]) return;
  const x=Math.max(0,Math.min(w-1,cmd.cursor[0]+cmd.dx));
  const y=Math.max(0,Math.min(h-1,cmd.cursor[1]+cmd.dy));
  const applied=await gameInput(page,cmd,cmd.cursor,[x,y]);
  received[k]={sent:applied.length>0,cursor:[x,y]};
}));
console.log('PAIR_OK '+JSON.stringify(received));
"""

MOVE = """
const targets = await Promise.all(pages.map(async ([k,page])=>{
  const [w,h] = await page.evaluate(()=>[innerWidth,innerHeight]);
  const [sw,sh] = data.sizes[k], a = data.actions[k];
  if (w!==sw || h!==sh) throw Error('viewport changed');
  return [page,w/2,h/2,a];
}));
const results = await Promise.allSettled(targets.map(async ([page,x,y,a])=>{
  try {
    if(data.attack) await page.keyboard.down('Space');
    if(a!=='wait'){
      await page.mouse.move(Math.round(x+a.dx),Math.round(y+a.dy),{label:'Lumine2 short move'});
      if(data.attack) await page.evaluate(()=>new Promise(resolve=>setTimeout(()=>resolve(true),360)));
      else await page.evaluate(()=>new Promise(resolve=>setTimeout(()=>resolve(true),110)));
    }
    if(data.attack) {
      await page.mouse.move(Math.round(x),Math.round(y),{label:'Stop'});
      await page.evaluate(()=>new Promise(resolve=>setTimeout(()=>resolve(true),800)));
    }
  } finally {
    try {
      if(data.attack) await page.keyboard.up('Space');
    } finally {
      await page.mouse.move(Math.round(x),Math.round(y),{label:'Center pointer'});
    }
  }
}));
if(results.some(r=>r.status==='rejected')) throw Error('movement interrupted');
console.log('PAIR_OK');
"""


def step(capture, move, goal, apply):
    initial = capture()
    assignment = team_plan.strategy(initial, goal)
    report = dict(assignment, applied=False)
    if assignment['strategy'] == 'hold':
        return dict(report, **team_motion.wait('战略等待'))
    fresh = capture()
    decision = team_motion.decide(fresh, assignment['roles'])
    report.update(decision)
    if not apply or not any(isinstance(a, dict) for a in decision['actions'].values()):
        return report
    before = {k: team_motion.locate(fresh[k]) for k in team_plan.SLOTS}
    latest = capture()
    current = {k: team_motion.locate(latest[k]) for k in team_plan.SLOTS}
    if not still_valid(before, current, decision['actions']):
        return dict(report, reason='位置已变化，取消本次移动')
    move(decision['actions'], {k:v['size'] for k,v in current.items()})
    report['applied'] = True
    return report


def run(goal, apply, *, hunt_seconds=0):
    with team_runtime.session(team_plan.SLOTS) as workers:
        return dict(_run(goal, apply, hunt_seconds), workers=workers)


def read_pages(request,source,payload):
    # Only retry established read-only captures, never clicks or ownership changes.
    try:
        return request(source,payload)
    except subprocess.TimeoutExpired:
        if payload['claim']:
            raise florr_status.Stopped('浏览器首次接管超时，检查页面归属后重试')
        try:
            return request(source,payload)
        except subprocess.TimeoutExpired:
            raise florr_status.Stopped('连续两次读取游戏画面超时，已停止输入')


def _run(goal, apply, hunt_seconds, *, observe=None, roster=team_plan.SLOTS):
    def request(body,payload):
        return ego(body,dict(payload,roster=list(roster)))
    with tempfile.TemporaryDirectory(prefix='team-ego-') as d:
        ids = request("""
if(entries.some(([,s])=>s.ownership!=='user')) throw Error('space busy');
console.log('PAIR_OK '+JSON.stringify(Object.fromEntries(entries.map(([k,s])=>[k,s.id]))));
""", {})
        index = 0

        def capture():
            nonlocal index
            paths = {k:str(Path(d)/f'{0 if observe else index}-{k}.png') for k in roster}
            captured = read_pages(request,OPEN + """
await Promise.all(pages.map(async ([k,p])=>{
  await p.waitForLoadState();
  await p.screenshot({path:data.paths[k]});
}));
console.log('PAIR_OK '+JSON.stringify(pages.map(([k])=>k)));
""", dict(ids=ids, claim=index == 0, paths=paths, watchCapture=bool(observe)))
            index += 1
            if not isinstance(captured,list) or any(k not in paths for k in captured):
                raise RuntimeError('浏览器截图回执不完整')
            return {k:paths[k] for k in captured}

        def move(actions, sizes):
            if observe:
                return request(OPEN + NATIVE,dict(ids=ids,actions=actions,sizes=sizes,engine=(ego_driver.ASSETS/"adaptive.mjs").as_uri()))
            request(OPEN + MOVE, dict(ids=ids, actions=actions, sizes=sizes, attack=bool(hunt_seconds or observe)))

        def start(slots, reconnect=False):
            def dispatch(points,ack):
                request(OPEN + START,dict(ids=ids,points=points,reconnect=ack))
            checked_start(capture,dispatch,slots,reconnect)

        monitor = florr_status.Monitor(capture, start if hunt_seconds or observe else None)
        try:
            if observe:
                return observe(monitor, move, start, roster)
            if hunt_seconds:
                import team_hunt
                result = team_hunt.trial(monitor.check, move, hunt_seconds, monitor=monitor)
            else:
                result = step(monitor.check, move, goal, apply)
            if monitor.attempted:
                result['restarted'] = sorted(monitor.attempted)
            reason = result.get('reason','本轮已结束')
            if monitor.attempted:
                reason = '/'.join(sorted(monitor.attempted))+' 已重进 · '+reason
            florr_status.publish(monitor.states,reason)
            return result
        except florr_status.Stopped as exc:
            return dict(reason=str(exc), states=monitor.states, restarted=sorted(monitor.attempted))
        except Exception:
            if not observe:
                florr_status.publish(monitor.states,'任务异常停止，请检查页面和模型连接')
            raise
        finally:
            request("""
for(const [,s] of entries){
  if(s.ownership==='agent'){
    const task = await useTaskSpace(s.name);
    await task.finish({keep:['p1']});
  }
}
console.log('PAIR_OK');
""", dict(ids=ids, cleanup=True))


def watch(monitor, move, start, roster):
    from team_live import Live
    # Live menus must go through the planner and the actor's verified packet.
    # No automatic button-center dispatcher in the live controller.
    import select, sys, time
    import team_vision

    class Changed(RuntimeError):
        pass

    capture = monitor.capture
    resume = False
    while True:
        active = tuple(capture())
        paused = {k:'editing' for k in roster if k not in active}
        if paused:
            team_vision.log(dict(game='florr',paused=paused,active=active))
        if not active:
            print(json.dumps(dict(states=paused,updated=int(time.time()),players={},
                                  hunting=False,phase='输入框正在编辑，已暂停操作')),flush=True)
            if select.select([sys.stdin],[],[],5)[0]:
                cmd=sys.stdin.readline()
                if not cmd:
                    return
                resume=cmd.strip()=='hunt'
            continue

        def current():
            paths = capture()
            if tuple(paths) != active:
                raise Changed('可操作角色已变化')
            return paths

        monitor.capture = current
        controller = Live(monitor,move,None,active)
        controller.paused_editors = paused
        if resume:
            controller.begin()
        try:
            controller.run()
            return
        except Changed:
            # Drain the previous session before building a new per-role worker map.
            resume = controller.hunt_requested
            if controller.thread:
                controller.thread.join()
        finally:
            monitor.capture = capture


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='接管 Duo A/B 完成一次协作判断，保留两个标签页')
    parser.add_argument('--goal', default='Florr 训练场两名游客互相靠近会合。')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--hunt', type=int, choices=range(1,181), metavar='SECONDS',
                       help='训练场结伴打怪测试，最多 180 秒')
    modes.add_argument('--move', action='store_true', help='通过位置复核后短暂移动一次')
    modes.add_argument('--watch', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--roles',type=int,default=2,choices=range(2,7),help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.watch:
        try:
            _run('', False, 0, observe=watch,roster=tuple("ABCDEF"[:args.roles]))
        except Exception as exc:
            print(json.dumps(dict(error=str(exc)[:160])), flush=True)
            raise SystemExit(1)
        raise SystemExit(0)
    print(json.dumps(run(args.goal, args.move, hunt_seconds=args.hunt), ensure_ascii=False))
