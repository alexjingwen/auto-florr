"""Florr-specific visual cues, control vocabulary and live dispatch."""
from pathlib import Path

import florr_status
import team_runtime
import team_vision
from team_vision import infer_step, log, objective, packet, review_sample, same_button


def attack_allowed(role):
    return role['task']=='play' and role.get('intent')=='attack' and not role.get('reposition')


def predict(slot, frame, role, *, idle=False):
    goal = objective(role).rstrip('。')
    task = role['task']
    if task == 'wait':
        return dict(action=None, actor_prompt=goal)
    if task != 'play':
        return infer_step(slot, frame, goal + '。指针在目标上时立即按下鼠标左键 LB。')
    retry = None
    if role.get('intent')=='avoid':
        prompt = goal + '。只移动鼠标，远离危险并前往安全区域。'
        if idle:
            retry = goal + '。快速移向安全的空地。'
    elif role.get('reposition'):
        prompt = goal + '。快速移动鼠标，离开障碍。'
        if idle:
            retry = '移动鼠标让花朵离开边缘，前往' + goal
    elif attack_allowed(role):
        prompt = goal + '。现在按住 Space 键不放，连续六个时间片保持攻击。'
        retry = goal + '。按住空格键攻击。'
    else:
        prompt = goal + '。向目标快速移动鼠标，控制花朵靠近。'
        if idle:
            retry = '向目标快速移动鼠标。' + goal
    response = team_runtime.infer(slot, frame, prompt, sampling=.65)
    action = packet(response.get('action'))
    if retry and action and not (action['dx'] or action['dy'] or any(action['keys'])):
        prompt = retry
        response = team_runtime.infer(slot, frame, prompt, sampling=.65)
    return dict(response, actor_prompt=prompt)


def visible_button(image, task, state, text):
    """Find a unique candidate to frame for Lumine2. Never return an input."""
    import cv2
    if task=='recover' and state=='unknown' and '继续' in text:
        label='继续'
    elif task=='enter' and state=='lobby':
        label='开始'
    elif task=='ack' and state in ('offline','lost') and '确定' in text:
        label='确定'
    else:
        return None
    h,w=image.shape[:2]
    bounds=((150,95,45),(255,190,155)) if label=='确定' else ((20,150,40),(145,250,165))
    rows=cv2.connectedComponentsWithStats(cv2.inRange(image,*bounds))[2]
    matches=[]
    for row in rows[1:]:
        x,y,bw,bh,area=map(int,row)
        if (.055*w<bw<.21*w and .025*h<bh<.095*h and 1.7<bw/bh<6 and
                area>.55*bw*bh and abs(x+bw/2-w/2)<w*.09 and .43*h<y+bh/2<.71*h):
            matches.append((label,x,y,bw,bh))
    return matches[0] if len(matches)==1 else None


def named_control(image, task, state, text):
    """Check the selected label inside the actual button on each frame."""
    import cv2
    name = {('enter','lobby'):'start', ('recover','unknown'):'continue',
            ('ack','offline'):'ack', ('ack','lost'):'ack'}.get((task,state))
    if not name or any(word in text for word in ('不要','禁止','取消','付费','购买','广告','验证','登录账号')):
        return None
    button=visible_button(image,task,state,text)
    if not button:
        return None
    _,x,y,w,h=button
    glyph=florr_status.labels()[name]
    mask=cv2.inRange(image[y:y+h,x:x+w],(186,)*3,(255,)*3)
    if min(h-glyph.shape[0],w-glyph.shape[1])<0:
        return None
    score=cv2.minMaxLoc(cv2.matchTemplate(mask,glyph,cv2.TM_CCORR_NORMED))[1]
    return button if score>.84 else None


def aim_prompt(button, pointer):
    label,x,y,w,h=button
    px,py=pointer
    if x+3<=px<x+w-3 and y+3<=py<y+h-3:
        target={'开始':'开始按钮，进入地图','继续':'继续按钮，返回游戏','确定':'确定按钮，确认断线'}[label]
        color='蓝色' if label=='确定' else '绿色'
        return f'点击中央{color}{target}。指针在目标上时立即按下鼠标左键 LB。', True
    horizontal='左' if px>=x+w-3 else '右' if px<x+3 else ''
    vertical='上' if py>=y+h-3 else '下' if py<y+3 else ''
    return f'向{horizontal}{vertical}方移动鼠标到{label}按钮上，仅输出鼠标位移。', False


def button_prediction(slot, view, aim):
    prompt, aligned = aim
    if not aligned:
        return dict(team_runtime.infer(slot,view,prompt,sampling=.65),actor_prompt=prompt)
    retry = '现在按住鼠标左键，持续200毫秒。'
    return infer_step(slot, view, prompt, retry_prompt=retry)


def turn(live,frames,plan,capture,move):
    import cv2
    for k in list(live.pending):
        role,response,receipt=live.pending.pop(k)
        view=Path(frames[k]).with_suffix('.pointer.png')
        if view.is_file() and florr_status.classify(frames[k])!='afk':
            review_sample('florr',k,role,response,view,frames[k],receipt)
    roles=plan['roles']
    tasks={k:r['task'] for k,r in roles.items()}
    live.strategy=plan['strategy']
    live.phase='Qwen · '+plan['brief'][:48]+' · Lumine2'
    states={k:florr_status.classify(f) for k,f in frames.items()}
    sizes={}
    results={}
    for k,role in roles.items():
        live.feedback[k]='Qwen · '+role['text'][:100]
        if (live.strategy=='hold' or tasks[k]=='wait' or states[k]=='afk' or (tasks[k]=='play' and states[k]!='playing')
                or (tasks[k]=='enter' and states[k]!='lobby')
                or (tasks[k]=='ack' and states[k] not in ('offline','lost'))):
            results[k]='等待 · '+states[k]
            continue
        h,w=cv2.imread(str(frames[k])).shape[:2]
        sizes[k]=[w,h]
        live.pointers.setdefault(k,[w//2,h//2])

    observed={}
    scopes={}
    controls={}
    def decide(k):
        try:
            # Steering starts at the neutral center, independent of the last menu click.
            path=Path(frames[k])
            image=cv2.imread(str(path))
            x,y=(n//2 for n in sizes[k])
            if tasks[k] in ('enter','recover','ack'):
                control=named_control(image,tasks[k],states[k],roles[k]['text'])
                if not control:
                    results[k]='未确认目标文字，等待重新规划'
                    return None
                controls[k]=control
                scopes[k]='verified_button'
                return None
            live.stats[k]['calls']+=1
            for color,width in [((0,0,0),4),((255,255,255),2)]:
                cv2.line(image,(x,y),(x+5,y+14),color,width)
                cv2.line(image,(x,y),(x+13,y+6),color,width)
                cv2.line(image,(x+4,y+4),(x+15,y+15),color,width)
            # Qwen chooses the field of view around the player.
            # Map model deltas back to CSS pixels when downsampling the map.
            width,height=sizes[k]
            scope=roles[k].get('focus','wide')
            scopes[k]=scope
            div={'wide':1,'panel':2,'close':3}.get(scope,1)
            w,h=width//div,height//div
            left=max(0,min(width-w,x-w//2))
            top=max(0,min(height-h,y-h//2))
            image=image[top:top+h,left:left+w]
            scale = min(1,640/w)
            if scale < 1:
                image=cv2.resize(image,(round(w*scale),round(h*scale)),interpolation=cv2.INTER_AREA)
            view=path.with_suffix('.pointer.png')
            if not cv2.imwrite(str(view),image):
                raise OSError('cursor view')
            response=predict(k,str(view),roles[k],idle=live.stats[k].get('idle',False))
            observed[k]=(response,view)
            parsed = packet(response.get('action'))
            if parsed and scale < 1:
                for axis in ('dx','dy'):
                    parsed[axis]=round(parsed[axis]/scale)
            return team_vision.radial_motion(parsed,live.pointers[k],sizes[k])
        except Exception as exc:
            results[k]='推理异常 '+type(exc).__name__
            return None

    packets=team_runtime.parallel(sizes,decide) if sizes else {}
    fresh=capture() if packets else {}
    actions={}
    for k,a in packets.items():
        if k in results:
            continue
        if k in controls:
            state=florr_status.classify(fresh[k])
            current=named_control(cv2.imread(str(fresh[k])),tasks[k],state,roles[k]['text'])
            click=team_vision.verified_click(controls[k],current,live.pointers[k])
            if click is None:
                results[k]='按钮变化，放弃旧动作'
            else:
                actions[k]=dict(click,cursor=live.pointers[k])
            continue
        if not a:
            results[k]='格式或输入未获允许'
        elif not (a['dx'] or a['dy'] or any(a['keys'])):
            results[k]='模型未输出输入'
        elif florr_status.classify(fresh[k])!=states[k]:
            results[k]='状态变化，放弃旧动作'
        elif tasks[k]=='play' and not attack_allowed(roles[k]) and any(
                key in ('LB','Space') for part in a['keys'] for key in part):
            results[k]='当前意图不允许攻击'
        elif tasks[k]!='play' and any(key!='LB' for part in a['keys'] for key in part):
            results[k]='恢复界面仅接受指针输入'
        else:
            actions[k]=dict(a,cursor=live.pointers[k])
    if actions:
        receipts=move(actions,sizes)
        for k,a in actions.items():
            entry=receipts.get(k,{})
            if not entry.get('sent'):
                results[k]='未收到页面回执'
                continue
            live.pointers[k]=entry['cursor']
            results[k]=dict(cursor=entry['cursor'],dx=a['dx'],dy=a['dy'],keys=a['keys'])
            live.stats[k]['moves']+=int(bool(a['dx'] or a['dy']))
            live.stats[k]['attacks']+=int(tasks[k]=='play' and any(
                key in ('LB','Space') for part in a['keys'] for key in part))
    for k,(response,view) in observed.items():
        if k not in actions and results[k]=='模型未输出输入' and florr_status.classify(fresh[k])==states[k]:
            review_sample('florr',k,roles[k],response,view,fresh[k],False)
        elif isinstance(results[k],dict) and response.get('raw') and any('LB' in part for part in actions[k]['keys']):
            live.pending[k]=(roles[k],response,results[k])
    for k in roles:
        # A rejected key also left the previous objective unexecuted.
        # Re-plan on a fresh frame. Never forward or repair a blocked key.
        live.stats[k]['idle'] = (tasks[k]=='play' and k in observed and
                                  results.get(k) in ('模型未输出输入','格式或输入未获允许'))
    live.receipts=results
    for k,r in results.items():
        live.feedback[k]+=' · '+str(r)[:110]
    report=dict(game='florr',strategy=plan['strategy'],roles=tasks,reason=plan['brief'][:48],
                inputs=results,score={k:live.stats[k].get('xp') for k in tasks})
    decoding = {k:dict(seconds=r.get('inferSec'), parsed=isinstance(r.get('action'),dict),
                       complete='<|action_end|>' in (r.get('raw') or ''))
                for k,(r,_) in observed.items()}
    log(dict(report,decoding=decoding,reposition=[k for k,r in roles.items() if r.get("reposition")],focus=scopes,plans=live.plans,pointers=live.pointers,states=states,objectives={k:r['text'] for k,r in roles.items()},packets=packets))
    report['reason']+=' 观察范围 '+str({k:r.get('focus') for k,r in roles.items()})
    return report
