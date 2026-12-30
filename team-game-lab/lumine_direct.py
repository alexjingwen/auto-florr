"""Lumine2 live control. Qwen gives tactical guidance, never target boxes or action packets."""

from functools import lru_cache
from pathlib import Path
import time

import team_runtime
import team_vision


GOAL = ('在 Florr 中生存、打怪、收集掉落并升级。优先避开危险，'
        '断线或阵亡后恢复游戏。自己看图决定下一步键鼠动作。')


def directory():
    return Path.home() / '.dsh/team-game/training'


def enabled():
    return (directory() / 'direct40/enabled').is_file()


@lru_cache(maxsize=1)
def heads(root):
    from button_actor import Cursor
    from link_reader import Link, MenuGate

    models = Link(), MenuGate(), Cursor()
    for model, path in zip(models, ('visual_actions/link.safetensors',
                                    'direct40/menu.safetensors',
                                    'policy38/cursor36.safetensors')):
        model.load_weights(str(root / path))
        model.eval()
    return models


def infer(tower, native, frames, goal, max_tokens, temperature):
    """Select the action class and its location from pixels on the owned MLX worker."""
    import cv2
    import mlx.core as mx
    import numpy as np
    import link_reader as link
    import button_actor
    from policy38_live import isolate

    paths = team_runtime.paired_button_paths(frames[-1], frames[0]) if len(frames) == 2 else None
    if not paths:
        raise ValueError('Missing paired observation')
    raw, marked = (cv2.imread(p) for p in paths)
    if raw is None or marked is None or raw.shape != marked.shape:
        raise ValueError('Invalid camera frame')
    model, classifier, cursor = heads(directory())
    pixels = link.pixels(raw)
    z = link.encode(tower, pixels)
    logits = classifier(link.pool(z)[None])[0]
    choice = int(mx.argmax(logits).item())
    if not choice:
        # Match the live field resolution. Map only relative displacement back to the viewport.
        height, width = marked.shape[:2]
        view = marked
        source = paths[1]
        if width > 640:
            view = cv2.resize(marked, (640, round(height*640/width)), interpolation=cv2.INTER_AREA)
            source = str(Path(source).with_suffix('.field.png'))
            if not cv2.imwrite(source, view):
                raise OSError('Field view unavailable')
        reply = native([source], goal, [], max_tokens, 'Instant', temperature)
        if reply.get('action') and view is not marked:
            mouse = reply['action']['mouse']
            mouse['dx'] = round(mouse['dx'] * width/view.shape[1])
            mouse['dy'] = round(mouse['dy'] * height/view.shape[0])
        return dict(reply, diagnostics=dict(reader='lumine2', selected='native'))

    label = link.menu[choice - 1]
    scores, offsets = model(mx.array(pixels)[None], z[None])
    h, w = raw.shape[:2]
    [(x, y, _)] = link.decode(np.asarray(scores[0]), np.asarray(offsets[0]),
                              [link.roles.index(label)], w, h)
    overlay = isolate(raw, marked)
    if overlay is None:
        raise ValueError('Cursor overlay out of sync')
    u, v, _ = button_actor.locate(cursor, overlay)
    if not np.isfinite([x, y, u, v]).all():
        raise ValueError('Invalid model output')
    return dict(action=dict(mouse=dict(dx=round(x-u), dy=round(y-v), wheel=0),
                            keys_33ms=[['LB'], [], [], [], [], []]),
                diagnostics=dict(reader='lumine2-menu40', selected=label))


def step(live, slot, capture, move, commander):
    import cv2
    import florr_actor

    live.guard()
    team_runtime.check_memory()
    frames, states = capture('direct')
    if 'afk' in states.values():
        live.check_screen(states)
    if slot not in frames:
        return
    commander.update(frames, states)
    path = Path(frames[slot])
    image = cv2.imread(str(path))
    if image is None:
        raise OSError('无法读取游戏画面')
    h, w = image.shape[:2]
    cursor = live.pointers.setdefault(slot, [w//2, h//2])
    if not (0 <= cursor[0] < w and 0 <= cursor[1] < h):
        cursor = live.pointers[slot] = [w//2, h//2]
    risk = florr_actor.field_risk(image) if states[slot] == 'playing' else None
    florr_actor.draw_cursor(image, cursor)
    marked = path.with_suffix('.pointer.png')
    if not cv2.imwrite(str(marked), image):
        raise OSError('无法保存光标视图')
    live.phase = f'Qwen 指挥 · Lumine2 自主操作 · {slot}'
    if commander.error:
        live.phase = f'Qwen 暂不可用 · {commander.error} · Lumine2 现场决策'
    stats = live.stats[slot]
    stats['calls'] += 1
    danger = []
    if states[slot] == 'playing':
        import actor_priority
        danger = actor_priority.danger('florr', risk, stats.get('_risk'))
        stats['_risk'] = risk
    else:
        stats.pop('_risk', None)
    objective = commander.objective(slot, GOAL, danger)
    order = commander.orders.get(slot, {}) if not danger else {}
    started = time.monotonic()
    reply = team_runtime.infer(slot, str(marked), objective, direct=True, raw_frame=str(path),
                               sampling=.7 if stats.get('idle') else 0)
    live.guard()
    seconds = round(time.monotonic()-started, 3)
    detail = reply.get('diagnostics') or {}
    selected = detail.get('selected', 'native')
    action = team_vision.packet(reply.get('action'))
    stats['idle'] = team_vision.confirmed_idle(reply)
    stats['_idle_count'] = stats.get('_idle_count', 0) + 1 if stats['idle'] else 0
    if not action or reply.get('parseError'):
        result = '动作格式无效'
    elif not (action['dx'] or action['dy'] or action.get('wheel') or any(action['keys'])):
        result = '模型等待'
    else:
        _, latest = capture('fresh')
        if 'afk' in latest.values():
            live.check_screen(latest)
        commander.observe(latest)
        if states[slot] != latest.get(slot):
            result = '场景已切换，重新观察'
        else:
            live.guard()
            team_runtime.check_memory()
            packet = dict(action, cursor=cursor)
            if detail.get('reader') == 'lumine2-menu40':
                packet['clickOnly'] = True
            entry = move({slot: packet}, {slot: [w, h]}).get(slot, {})
            if entry.get('sent'):
                live.pointers[slot] = entry['cursor']
                stats['moves'] += int(bool(action['dx'] or action['dy']))
                stats['attacks'] += int(selected == 'native' and
                                        any('LB' in keys or 'Space' in keys for keys in action['keys']))
                result = dict(action, cursor=entry['cursor'], sent=True)
            else:
                result = '未收到页面回执'
    live.receipts[slot] = result
    heading = ('紧急避险 · ' if danger else
               'Qwen · '+objective.split('。')[0]+' · ' if order else '')
    live.feedback[slot] = heading + f'Lumine2 · {selected} · {seconds}s · ' + (
        '已发送' if isinstance(result, dict) else result)
    report = dict(game='florr', actorSource='lumine2-direct', selected=selected,
                  seconds=seconds, states=states, inputs={slot: result}, roles={slot: selected},
                  objectives={slot: objective}, combat={slot: danger}, score={slot: stats.get('xp')},
                  checks={slot: dict(verify=order.get('verify'), fallback=order.get('fallback'),
                                     consecutiveIdle=stats['_idle_count'], state=states[slot])})
    live.context.remember(report)
    team_vision.log(report)


def run(live, capture, move, reader):
    from florr_command import Commander
    commander = Commander(live, reader)
    live.strategy = 'solo'
    # Each role starts from a new capture, not one queued behind a slow partner.
    while not live.cancel.is_set():
        # Dispatch a visible outage before long field inference on the shared worker.
        # Ordering only. Every role still gets a turn, selected by its own model.
        with live.io:
            states = dict(live.camera.states)
        for slot in sorted(live.roster, key=lambda k: states.get(k) not in ('offline', 'lost')):
            step(live, slot, capture, move, commander)
