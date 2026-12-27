"""Small live comparison. Only Qwen writes the temporary library and only Lumine2 acts.

Run python3 web_transfer.py [--memory] > turns.jsonl. Requires the project's
Qwen credentials, Ego Lite and local Lumine2 weights. Screens and in-game rules
are sent to the configured planner. Layouts are randomized by each game.
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import tempfile
import time
import uuid

import ego_driver as ego
import game_knowledge as kb
import team_runtime as runtime
import team_web as web


def learn(db, game, tag):
    html = (ego.ASSETS/'games-local'/f'{game}.html').read_text()
    rule = re.search(f'id="{tag}">([^<]+)', html)[1]
    kb.maintain(db, game, {'web1': dict(kind='web', text=rule, url='local://games/'+game)})
    snapshot = kb.snapshot(game, kb.DB)
    if not snapshot.get('nodes'):
        raise RuntimeError(f'{game}: no rules extracted')
    return str(snapshot['version'])


def play(space, reuse, game, pin, frame, memory):
    os.environ['AUTOPLAY_KB_'+game.upper()] = pin
    with ego.local_page(game) as url:
        data = dict(game=game, spaces={'A':space}, url=url, frames={'A':str(frame)},
                    start=True, reuse=reuse, cursors={}, commands={},
                    module=(ego.ASSETS/'local.mjs').as_uri())
        state = web.turn(data)
        history, previous, stalled = [], {}, 0
        for step in range(3):
            runtime.check_memory()
            start = time.monotonic()
            roles = web.plan(game, data['frames'], state, history)
            role, before = roles['A'], state['A']
            record = dict(game=game, pin=pin, memory=bool(memory), step=step,
                          role=role, before=before, plan_seconds=time.monotonic()-start)
            if role['task']=='wait' or before['done']:
                print(json.dumps(record, ensure_ascii=False), flush=True)
                break
            image = frame.read_bytes()
            result = web.actor_step('A', str(frame), role, before, previous, None, memory)
            command = web.command(game, result)
            data.update(start=False, cursors={'A':before['cursor']}, commands={'A':command})
            runtime.check_memory()
            state = web.turn(data)
            after = state['A']
            previous = dict(sent=after['sent'], dx=after['cursor'][0]-before['cursor'][0],
                            dy=after['cursor'][1]-before['cursor'][1])
            stalled = web.stalled_steps(stalled, before, after, image==frame.read_bytes())
            after['stalled'] = stalled
            history.append(dict(roles=roles, inputs={'A':after['sent']},
                                score={'A':after['score']}, stalled={'A':stalled}))
            diagnostics = result.get('diagnostics') or {}
            packet = web.team_vision.packet(result.get('action'))
            status = 'sent' if after['sent'] else ('invalid' if not packet else 'idle' if not command else 'blocked')
            record.update(command=command, after=after, status=status,
                          diagnostics={k:diagnostics[k] for k in ('selected','localized','count','retry')
                                       if k in diagnostics},
                          seconds=time.monotonic()-start)
            print(json.dumps(record, ensure_ascii=False), flush=True)
            if after['done']:
                break


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--memory', action='store_true', help='also test with prior action examples')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        kb.DB = Path(folder)/'knowledge.sqlite3'
        with closing(kb.connect(kb.DB)) as db:
            pins = {g:learn(db,g,t) for g,t in [('lights','tip'), ('dock','msg')]}
        modes = [None]
        if args.memory:
            modes.append(Path.home()/'.dsh/team-game/training/batch01')
        space = 'Web-transfer-'+uuid.uuid4().hex
        reuse = False
        for memory in modes:
            with runtime.session('A', compact=True, memory=memory):
                for game in ('lights','dock'):
                    play(space, reuse, game, pins[game], Path(folder)/'frame.png', memory)
                    reuse = True
                for game in ('dock','lights'):
                    play(space, reuse, game, 'off', Path(folder)/'frame.png', memory)
        ego.finish(space, os.environ)


if __name__ == '__main__':
    main()
