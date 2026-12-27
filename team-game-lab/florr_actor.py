"""Florr-specific visual cues, control vocabulary and live dispatch."""
from pathlib import Path

import florr_status
import team_runtime
from team_vision import infer_step, log, objective, packet, review_sample, same_button


def predict(slot, frame, role, *, idle=False):
    goal = objective(role).rstrip('。')
    task = role['task']
    if task == 'wait':
        return dict(action=None, actor_prompt=goal)
    if task != 'play':
        return infer_step(slot, frame, goal + '。指针在目标上时立即按下鼠标左键 LB。')
    retry = None
    if role.get('reposition'):
        prompt = goal + '。快速移动鼠标，离开障碍。'
        if idle:
            retry = '移动鼠标让花朵离开边缘，前往' + goal
    elif idle and any(word in goal for word in ('攻击','打怪','击杀','消灭')):
        prompt = goal + '。现在按住 Space 键不放，连续六个时间片保持攻击。'
        retry = '现在按住 Space 键不放，连续六个时间片保持攻击。'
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
        if (tasks[k]=='wait' or states[k]=='afk' or (tasks[k]=='play' and states[k]!='playing')
                or (tasks[k]=='enter' and states[k]!='lobby')
                or (tasks[k]=='ack' and states[k] not in ('offline','lost'))):
            results[k]='等待 · '+states[k]
            continue
        h,w=cv2.imread(str(frames[k])).shape[:2]
        sizes[k]=[w,h]
        live.pointers.setdefault(k,[w//2,h//2])

    observed={}
    scopes={}
    buttons={}
    def decide(k):
        live.stats[k]['calls']+=1
        try:
            # Browser screenshots omit the cursor. Show only the last reported
            # device location, never a target, recommended path or button.
            path=Path(frames[k])
            image=cv2.imread(str(path))
            x,y=live.pointers[k]
            button=visible_button(image,tasks[k],states[k],roles[k]['text'])
            if button:
                buttons[k]=button
            for color,width in [((0,0,0),4),((255,255,255),2)]:
                cv2.line(image,(x,y),(x+5,y+14),color,width)
                cv2.line(image,(x,y),(x+13,y+6),color,width)
                cv2.line(image,(x+4,y+4),(x+15,y+15),color,width)
            # Qwen selects a field of view around the current cursor.
            # Map model deltas back to CSS pixels when downsampling the map.
            width,height=sizes[k]
            scope=roles[k].get('focus','wide')
            if tasks[k] in ('enter','ack') and abs(x-width/2)<width/9 and abs(y-height/2)<height/9:
                scope='close'
            scopes[k]=scope
            div={'wide':1,'panel':2,'close':3}.get(scope,1)
            w,h=width//div,height//div
            left=max(0,min(width-w,x-w//2))
            top=max(0,min(height-h,y-h//2))
            if button:
                _,bx,by,bw,bh=button
                cx,cy=bx+bw//2,by+bh//2
                div=3 if abs(x-cx)<width//7 and abs(y-cy)<height//7 else 2
                w,h=width//div,height//div
                if abs(x-cx)>=w//2 or abs(y-cy)>=h//2:
                    w,h=width,height
                left=max(0,min(width-w,cx-w//2))
                top=max(0,min(height-h,cy-h//2))
                scopes[k]='button'
            image=image[top:top+h,left:left+w]
            scale = min(1,640/w) if tasks[k]=='play' else 1
            if scale < 1:
                image=cv2.resize(image,(round(w*scale),round(h*scale)),interpolation=cv2.INTER_AREA)
            view=path.with_suffix('.pointer.png')
            if not cv2.imwrite(str(view),image):
                raise OSError('cursor view')
            if button:
                prompt = aim_prompt(button,(x,y))
                response = button_prediction(k,view,prompt)
            else:
                response=predict(k,str(view),roles[k],idle=live.stats[k].get('idle',False))
            observed[k]=(response,view)
            parsed = packet(response.get('action'))
            if parsed and scale < 1:
                for axis in ('dx','dy'):
                    parsed[axis]=round(parsed[axis]/scale)
            return parsed
        except Exception as exc:
            results[k]='推理异常 '+type(exc).__name__
            return None

    packets=team_runtime.parallel(sizes,decide) if sizes else {}
    fresh=capture() if packets else {}
    actions={}
    for k,a in packets.items():
        if k in results:
            continue
        if not a:
            results[k]='格式或输入未获允许'
        elif not (a['dx'] or a['dy'] or any(a['keys'])):
            results[k]='模型未输出输入'
        elif florr_status.classify(fresh[k])!=states[k]:
            results[k]='状态变化，放弃旧动作'
        elif tasks[k]!='play' and any(key!='LB' for part in a['keys'] for key in part):
            results[k]='恢复界面仅接受指针输入'
        elif tasks[k]!='play' and any(a['keys']) and k not in buttons:
            results[k]='未确认唯一按钮，取消点击'
        else:
            if k in buttons:
                button=buttons[k]
                current = visible_button(cv2.imread(str(fresh[k])),tasks[k],states[k],roles[k]['text'])
                if not same_button(button,current):
                    results[k]='按钮变化，放弃旧动作'
                    continue
                _,bx,by,bw,bh=current
                x,y=live.pointers[k]
                if any(a['keys']) and not (bx<=x+a['dx']<bx+bw and by<=y+a['dy']<by+bh):
                    results[k]='落点不在按钮内，未执行'
                    continue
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
