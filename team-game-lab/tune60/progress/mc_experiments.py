"""Publish read-only MC experiment summaries to a local AutoPlay web root.

Run once for completed datasets, or with --follow while an experiment writes.
The server can serve the projections without access to the raw run directories.
"""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import game_progress
import time


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    os.replace(f.name, path)


def dump(data):
    return json.dumps(data, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()


def read(path):
    try:
        return json.loads(path.read_bytes())
    except (OSError, ValueError):
        return {}


def last(path):
    try:
        with path.open('rb') as f:
            f.seek(max(0, f.seek(0, 2) - 131072))
            for line in reversed(f.readlines()):
                if line.endswith(b'\n'):
                    with contextlib.suppress(ValueError):
                        return json.loads(line)
    except OSError:
        pass
    return {}


class Stream:
    """Read completed JSONL rows once, even while an append is in progress."""
    def __init__(self):
        self.offset = 0
        self.inode = None

    def read(self, path):
        if not path.is_file():
            return
        with path.open('rb') as f:
            st = os.fstat(f.fileno())
            if self.inode not in (None, st.st_ino) or st.st_size < self.offset:
                raise ValueError('log replaced')
            self.inode = st.st_ino
            f.seek(self.offset)
            while True:
                line = f.readline()
                if not line.endswith(b'\n'):
                    break
                yield json.loads(line)
                self.offset = f.tell()


class Records:
    def __init__(self, root, start):
        self.progress = game_progress.experiment(root, start)
        self.rows = []
        self.turns = Stream()
        self.vision = Stream()
        self.frames = {}
        self.seen = self.linked = 0
        self.last = None
        self.waiting = []
        self.index = 0
        self.revision = None

    def associate(self):
        for wait_idx, (t, pic) in enumerate(self.waiting):
            while self.index < len(self.rows) and self.rows[self.index]['t'] < t:
                self.index += 1
            if self.index >= len(self.rows):
                self.waiting = self.waiting[wait_idx:]
                return
            if self.rows[self.index]['begin'] <= t:
                self.rows[self.index]['frame'] = pic
        self.waiting.clear()



def summary(r):
    state = r['after']
    return dict(i=r['i'], begin=r['t'], t=r['end'], cmd=str(r.get('cmd') or '无有效指令')[:140],
                goal=str((r.get('decision') or {}).get('goal') or '')[:200],
                status=r['status'], detail=str(r.get('detail') or '')[:120],
                inputs=r.get('inputs'), ok=r.get('ok'), delta=r.get('delta'),
                ms=(r.get('meta') or {}).get('ms'), pos=state.get('pos'),
                hp=state.get('hp'), food=state.get('food'), life=state.get('life'))


class Publisher:
    def __init__(self, folder):
        self.folder = folder
        self.cache = {}

    def picture(self, source, dest, expected=None):
        if not source.is_file() or source.is_symlink() or source.stat().st_size > 5000000:
            return None
        stamp = source.stat().st_mtime
        data = source.read_bytes()
        if not data.startswith(b'\x89PNG\r\n\x1a\n') or not data.endswith(b'IEND\xaeB`\x82'):
            return None
        digest = hashlib.sha256(data).hexdigest()
        if expected and digest != expected:
            return None
        name = (digest if expected else 'latest') + '.png'
        path = dest / name
        if not path.exists() or (not expected and path.stat().st_mtime != stamp):
            atomic(path, data)
            os.utime(path, (stamp, stamp))
        return dict(name=name, ts=stamp)

    def snapshot(self, spec):
        key = spec['id']
        if not re.fullmatch('[a-z0-9-]{1,48}', key):
            raise ValueError('experiment id')
        root = Path(spec['path'])
        dest = self.folder / key
        start = read(root/'start.json')
        if not start:
            return dict(id=key, title=spec['title'], status='等待开始')
        log = root/'turn.jsonl'
        vision = root/'vision.jsonl'
        clock = root/'clock.jsonl'
        done = read(root/'done.json')
        progress = last(clock)
        ts = clock.stat().st_mtime if clock.exists() else (root/'start.json').stat().st_mtime
        status = ('已完成' if done.get('span', -1) >= start['goal'] else
                  '已中断' if spec.get('error') or (root/'world-final').exists() else
                  '更新超时' if time.time()-ts > 120 else '运行中')
        version = [p.stat().st_mtime_ns if p.is_file() else 0 for p in (log, vision)]
        # Timestamps are strings at the JS boundary to keep nanosecond precision.
        revision = '-'.join(map(str,version))
        if key not in self.cache or self.cache[key].progress.path.parent!=root:
            self.cache[key] = Records(root, start)
        book = self.cache[key]
        if book.revision != revision:
            before = len(book.rows)
            updated = log.stat().st_mtime if log.exists() else ts
            for row in book.turns.read(log):
                book.rows.append(summary(row))
                if row['i'] > book.progress.data.get('step',0):
                    game_progress.record_turn(book.progress, row, updated)
            if before != len(book.rows):
                book.progress.save(force=True)
            for x in book.vision.read(vision):
                book.seen += 1
                image = (x.get('sample') or {}).get('image','')
                if not re.fullmatch('[0-9a-f]{64}', image):
                    continue
                if image not in book.frames:
                    pic = self.picture(root/'frames'/(image+'.png'), dest, image)
                    if not pic:
                        continue
                    book.frames[image] = pic
                # Identical screens share a file, not necessarily a capture time.
                book.last = dict(book.frames[image])
                if progress.get('t') is not None:
                    book.last['ts'] = round(ts - progress['t'] + x['t'], 3)
                book.linked += 1
                book.waiting.append((x['t'], book.last))
            book.associate()
            book.waiting=book.waiting[-512:]
            if before != len(book.rows) or book.revision is None or book.linked:
                atomic(dest/'turns.json', dump(book.rows))
            book.revision = revision
        rounds, count, linked, latest = len(book.rows), book.seen, book.linked, book.last
        # Only an explicitly registered live render can be used. Never cross runs.
        if 'render' in spec:
            with contextlib.suppress(OSError):
                self.picture(Path(spec['render']), dest)
            frame = dest/'latest.png'
            if frame.is_file():
                latest = dict(name=frame.name, ts=frame.stat().st_mtime)
        final = read(root/'boundary.json').get('state')
        state = final or last(root/'risk.jsonl') or last(log).get('after') or {}
        return dict(id=key, title=spec['title'], status=status, reason=spec.get('error',''),
                    model=start['model'], ts=ts, tick=progress.get('tick'), fixed=start.get('advance_time') is False,
                    span=done.get('span', progress.get('span',0)), target=start['goal'],
                    rounds=rounds, revision=revision, frame=latest, count=count, linked=linked,
                    hp=state.get('hp'), food=state.get('food'), life=state.get('life'),
                    stock=state.get('stock') or {}, gear=state.get('gear') or book.progress.data.get('observation',{}).get('gear') or {},
                    state=book.progress.data or None, unique=len(book.frames),stateMode=spec.get('stateMode','record'))

    def publish(self, specs):
        runs = []
        for spec in specs:
            try:
                runs.append(self.snapshot(spec))
            except (KeyError, ValueError, OSError, TypeError) as exc:
                self.cache.pop(spec.get('id'),None)
                print('Cannot read experiment',type(exc).__name__,flush=True)
                runs.append(dict(id=spec['id'],title=spec['title'],status='数据暂不可用'))
        data = dump(runs)
        if data != getattr(self,'previous',None):
            atomic(self.folder/'index.json', data)
            self.previous = data
        return runs


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('registry',type=Path)
    cli.add_argument('--output',type=Path,default=Path(__file__).resolve().parent/'web'/'mc-runs')
    cli.add_argument('--follow',action='store_true')
    args = cli.parse_args()
    os.umask(0o077)
    args.output.mkdir(parents=True, exist_ok=True)
    publisher = Publisher(args.output)
    with (args.output/'.publisher.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        while True:
            result = publisher.publish(json.loads(args.registry.read_text()))
            if not args.follow or all(x['status'] in ('已完成','已中断') for x in result):
                break
            time.sleep(5)


if __name__ == '__main__':
    main()
