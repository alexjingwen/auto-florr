"""Multi-character rounds for the bundled Ego Lite games."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import uuid

import ego_driver
import game_context
import game_knowledge
import qwen_planner as qwen
import team_runtime
import team_vision

GOALS = dict(lights='用方向键移动蓝框，亮灯时按空格关灯',runner='用上下方向键避开障碍',
             mine='点击安全格子避开地雷',target='点击圆形目标',coord='点击目标归位',
             dock='按住鼠标左键拖动飞船到港口')


def plan(game,frames,state=None,previous=None):
    library=game_knowledge.context(game)
    # Explicit off is the matched control. Unconfigured games keep the lean schema.
    if not library.get('nodes') and os.getenv('AUTOPLAY_KB_'+game.upper()) is None:
        library=None
    return team_vision.assignments(game,frames,state or {},
        previous if previous is not None else game_context.previous(game),
        '依据界面规则完成当前关卡或提高得分。各窗口独立，不把队友的进度当作本人进度。stalled表示连续停滞步数，有格子光标时只看棋盘状态变化。达到2步时先看文字提示，重新判断阻碍，换一个具体可验证的子目标，勿复述失败计划。',
        web_library=library)


def stalled_steps(previous, before, after, same_frame):
    # A pointer can move independently of the game's selection.
    if before.get('cell') is not None and after.get('cell') is not None:
        changed = any(before.get(k)!=after.get(k) for k in ('score','cell','lit','lane'))
        return 0 if after['done'] or changed else previous + 1
    if after['done'] or not same_frame or any(
            before.get(k)!=after.get(k) for k in ('cursor','score','cell','lane')):
        return 0
    return previous + 1


def command(game,result):
    cmd=team_vision.packet(result.get('action'))
    if cmd and (cmd['dx'] or cmd['dy'] or cmd.get('wheel') or any(cmd['keys'])):
        return cmd
    return None


SCRIPT = """
const {gameInput}=await import(new URL('./adaptive.mjs',data.module).href);
const {observe} = await import(data.module);
const results = {};
for (const [k,name] of Object.entries(data.spaces)){
  const task = data.start && !data.reuse ? await createTaskSpace(name) : await useTaskSpace(name);
  const p = task.page('p1');
  if(data.start) await p.goto(data.url);
  await p.snapshot();
  if(await p.url() !== data.url || (await task.pages()).length!==1) throw Error('unexpected page');
  const [w,h] = await p.evaluate(()=>[innerWidth,innerHeight]);
  let [x,y] = data.cursors[k] || [Math.floor(w/2), Math.floor(h/2)];
  let state = await p.evaluate(observe,data.game);
  const cmd = data.commands[k];
  let sent = false;
  if(cmd && (!state.msg || data.recover?.[k])){
    const nx=Math.max(0,Math.min(w-1,x+cmd.dx)),ny=Math.max(0,Math.min(h-1,y+cmd.dy));
    const applied=await gameInput(p,cmd,[x,y],[nx,ny]);
    x=nx;y=ny;
    sent=applied.length>0;
    state = await p.evaluate(observe,data.game);
  }
  if(data.start) await p.mouse.move(x,y,{label:'Center pointer'});
  await p.screenshot({path:data.frames[k]});
  results[k]={cursor:[x,y],size:[w,h],score:state.score,done:!!state.msg,sent,
              lane:state.lane,cell:state.cursor,lit:state.lit};
}
console.log('WEB_RESULT '+JSON.stringify(results));
"""


def turn(data):
    source = 'const data='+json.dumps(data)+';\n'+SCRIPT
    proc = subprocess.run([ego_driver.EGO,'nodejs'],input=source,capture_output=True,text=True,timeout=35)
    for line in (proc.stdout+'\n'+proc.stderr).splitlines():
        if not proc.returncode and line.startswith(ego_driver.PREFIX):
            return json.loads(line[len(ego_driver.PREFIX):])
    raise RuntimeError('Ego Lite 未确认角色页面或输入')


def actor_step(slot, frame, role, state, previous, controls, memory):
    if team_runtime.action44_active(slot) and role['task'] != 'wait':
        import cv2, florr_actor
        raw = Path(frame)
        view = raw.with_suffix('.pointer.png')
        image = cv2.imread(str(raw))
        florr_actor.draw_cursor(image, state['cursor'])
        if not cv2.imwrite(str(view), image):
            raise OSError("Unable to create pointer view")
        goal = team_vision.objective(role)
        result = team_runtime.infer(slot, str(view), goal, raw_frame=str(raw))
        return dict(result, actor_prompt=goal)
    if memory and role['task']=='play':
        goal=team_vision.objective(role)
        response=team_runtime.infer(slot,frame,goal,cursor=state['cursor'])
        return dict(response,actor_prompt=goal)
    return team_vision.predict(slot,frame,role,pointer=state['cursor'],
        size=state['size'],controls=controls,previous=previous)


def run(game, count, steps):
    if game not in ego_driver.LOCAL or not 1 <= count <= 6 or not 1 <= steps <= 100:
        raise ValueError('游戏、角色数或步数无效')
    slots = 'ABCDEF'[:count]
    name = 'AutoPlay-'+uuid.uuid4().hex
    spaces = {k:name+'-'+k for k in slots}
    memory=Path.home()/'.dsh/team-game/training/batch01'
    if os.getenv('AUTOPLAY_ACTION_MEMORY')=='0' or not (memory/'train.jsonl').is_file():
        memory=None
    use_general = team_runtime.action44_enabled()
    with team_runtime.session(slots,compact=use_general,memory=None if use_general else memory) as workers, ego_driver.local_page(game) as url, tempfile.TemporaryDirectory() as d:
        frames = {k:str(Path(d)/(k+'.png')) for k in slots}
        data = dict(game=game,spaces=spaces,url=url,frames=frames,start=True,cursors={},commands={},
                    module=(ego_driver.ASSETS/'local.mjs').as_uri())
        try:
            state = turn(data)
            inputs = 0
            stalled = dict.fromkeys(slots,0)
            previous=game_context.previous(game)
            for _ in range(steps):
                team_runtime.check_memory()
                roles=plan(game,frames,state,previous)
                active=[k for k in slots if roles[k]['task']!='wait' and
                        (not state[k]['done'] or roles[k]['task']=='recover')]
                if not active:
                    break
                candidates={}
                def predict(k):
                    try:
                        prev = dict(sent=state[k]['sent'])
                        if k in data['cursors']:
                            x,y = data['cursors'][k]
                            prev.update(dx=state[k]['cursor'][0]-x,dy=state[k]['cursor'][1]-y)
                        r=actor_step(k,frames[k],roles[k],state[k],prev,GOALS.get(game),memory)
                        first=Path(d)/(k+'-before.png')
                        first.write_bytes(Path(frames[k]).read_bytes())
                        candidates[k]=(r,first)
                        return command(game,r)
                    except team_runtime.ResourceBusy:
                        raise
                    except Exception as exc:
                        team_vision.log(dict(game=game,role=k,error=type(exc).__name__))
                        return None
                data.update(start=False,cursors={k:v['cursor'] for k,v in state.items()},
                            recover={k:roles[k]['task']=='recover' for k in active},
                            commands=team_runtime.parallel(active,predict))
                team_runtime.check_memory()
                prior = state
                state = turn(data)
                for k in slots:
                    if k not in candidates:
                        stalled[k] = 0
                        continue
                    same = candidates[k][1].read_bytes()==Path(frames[k]).read_bytes()
                    stalled[k] = stalled_steps(stalled[k],prior[k],state[k],same)
                for k,(r,first) in candidates.items():
                    team_vision.review_sample(game,k,roles[k],r,first,frames[k],state[k]['sent'])
                inputs += sum(v['sent'] for v in state.values())
                event=dict(roles=roles,stalled=stalled.copy(),inputs={k:v['sent'] for k,v in state.items()},
                               score={k:v['score'] for k,v in state.items()})
                previous=(previous+[event])[-3:]
                team_vision.log(dict(game=game,**event))
            return dict(game=game,inputs=inputs,workers=workers,roles=roles,stalled=stalled,scoreLabel='各角色',
                        score=' / '.join(str(state[k]['score']) for k in slots))
        finally:
            team_runtime.parallel(slots,lambda k:ego_driver.finish(spaces[k],os.environ))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('game',choices=sorted(ego_driver.LOCAL))
    parser.add_argument('--roles',type=int,default=2)
    parser.add_argument('--steps',type=int,default=5)
    args = parser.parse_args()
    def stop(*_):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM,stop)
    try:
        print(ego_driver.PREFIX+json.dumps(run(args.game,args.roles,args.steps)))
    except Exception as exc:
        print('[error]',str(exc)[:140])
        raise SystemExit(1)
