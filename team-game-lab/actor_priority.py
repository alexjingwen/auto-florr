"""Choose the source of an objective, never the action."""
import math

def number(n):
    return type(n) in (float,int) and math.isfinite(n)

def danger(game,state,previous=None):
    previous=previous or {}
    reasons=[]
    if game=='minecraft':
        if state.get('gameMode')!='survival' or not number(state.get('health')) or state['health']<=0:
            return []
        risk=state.get('safety') or {}
        hp=state['health']
        if risk.get('enemy'): reasons.append('附近有威胁')
        if risk.get('wet') and hp<12: reasons.append('水中且生命偏低')
        if hp<=6: reasons.append('生命危急')
        old=previous.get('health')
    elif game=='florr':
        hp=state.get('hp')
        if not number(hp) or not 0<hp<=1: return []
        old=previous.get('hp')
        ranges=[d for _,_,d in state.get('bars',[]) if number(d)]
        if ranges and min(ranges)<(.33 if hp<.72 else .16): reasons.append('近身风险')
        if sum(d<.24 for d in ranges)>1: reasons.append('近处多个标记')
        if hp<.32: reasons.append('生命危急')
    else:
        return []
    if number(old) and old-hp>=(.06 if game=='florr' else 1):
        reasons.append('生命下降')
    return reasons

def local_goal(reasons):
    if not reasons: raise ValueError('missing risk observation')
    return dict(task='play',focus='wide',urgent=True,
                text='当前观测到'+'、'.join(reasons)+'。根据最新画面独立判断，优先保障生存。')


def infer(game,slot,frame,role,height=0):
    """Fixed action vocabulary, with neutral option. The model picks the vector."""
    import team_runtime,team_vision
    if not role.get('urgent'): raise ValueError('not an emergency')
    prompt=role['text']
    if game=='florr':
        prompt+='你是画面中心的角色。观察附近生物和障碍，自行选择安全方向，移动鼠标让角色脱离危险。'
        if role.get('observed',{}).get('bars'):
            prompt+='留意附近生物的血条，结合画面自行识别位置和威胁。'
        # Keep the direction set symmetric. No moving trajectory shares
        # the initial zero horizontal token with the idle trajectory.
        angles=[(j+.5)*math.pi/8 for j in range(16)]
        moves=[[0,0]]+[[round(height*.24*math.cos(a)),round(height*.24*math.sin(a))] for a in angles]
        opts=dict(moves=moves,retry=True,buttons=[None,'Shift','RB'])
    elif game=='minecraft':
        prompt+='这是 Minecraft 第一人称画面。结合可通行地形，自主选择 WASD 移动方向脱离危险。'
        if role.get('terrain'): prompt+='附近地形观测：'+str(role['terrain'])
        opts=dict(vocabulary='locomotion',retry=True)
        terrain=role.get('terrain') or {}
        if terrain:
            opts['clearance']={key:terrain[direction][0] for direction,key in zip('前右后左','WDSA')
                               if terrain.get(direction)}
    else:
        raise ValueError('unsupported game')
    if role.get('recheck'):
        # No direction is chosen here. Idle remains a valid native model output,
        # but no longer receives the trajectory prior after a confirmed idle.
        prompt+='上一帧未产生动作，请复核现场。'
        if game=='florr': opts['moves']=moves[1:]
        else: opts.update(recheck=True,hurtRetry=bool(role.get('hurtRetry')),dry=role.get('dry') is True)
    opts['uniform']=True
    result=team_runtime.infer(slot,str(frame),prompt,steering=opts)
    cmd=team_vision.packet(result.get('action'))
    diag=result.get('diagnostics') or {}
    if cmd and not (any(cmd['keys']) or cmd['dx'] or cmd['dy'] or cmd.get('wheel')):
        return dict(result,actor_prompt=prompt,radial=False)
    if not cmd or cmd.get('wheel') or ('selected' in diag and not diag['selected']):
        return dict(result,action=None,actor_prompt=prompt)
    if game=='florr' and (any(k not in ('Shift','RB') for keys in cmd['keys'] for k in keys)
                          or abs(cmd['dx'])>height or abs(cmd['dy'])>height):
        return dict(result,action=None,actor_prompt=prompt)
    return dict(result,actor_prompt=prompt,radial=game=='florr')
