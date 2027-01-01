"""只记录阶段时序和分类计数，不记录提示词、图片、用户名、物品或按键。"""
import argparse
from collections import Counter, defaultdict
import json
import math
import os
import threading
import time

_LOCK = threading.Lock()
_ORIGIN = time.time() * 1000 - time.monotonic() * 1000


def now():
    return round(time.monotonic() * 1000, 3)


def emit(event):
    path = os.getenv('AUTOPLAY_JOY_MC_TRACE')
    if not path:
        return
    line = json.dumps(event, ensure_ascii=False, allow_nan=False) + '\n'
    # 多个角色可以并行，单条记录不分开写。
    with _LOCK:
        fd = os.open(path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
        try:
            os.write(fd, line.encode())
        finally:
            os.close(fd)


def span(row, key, start, end):
    if start is not None and end is not None:
        row[key] = round(end-start, 3)


def finish(row, reply=None):
    """桥接时钟转到本进程单调时间轴。负值表示系统时钟跳变。"""
    if not row:
        return
    js = (reply or {}).get('joyTime') or {}
    for key, name in [('start','bridge'),('first','firstInput'),('end','bridgeEnd')]:
        if js.get(key) is not None:
            row[name] = round(js[key] - _ORIGIN, 3)
    for key, start, end in (
            ('captureMs','capture','frame'), ('decisionMs','frame','decision'),
            ('inferMs','infer','decision'), ('preflightMs','decision','dispatch'),
            ('inputMs','dispatch','ack'), ('bridgeMs','bridge','bridgeEnd'),
            ('frameToAckMs','frame','ack'), ('captureToAckMs','capture','ack'),
            ('frameToFirstMs','frame','firstInput'), ('inferToFirstMs','infer','firstInput'),
            ('decisionToFirstMs','decision','firstInput'), ('inputToFeedbackMs','firstInput','feedback'),
            ('frameToFeedbackMs','frame','feedback'), ('cycleMs','capture','feedback')):
        span(row, key, row.get(start), row.get(end))
    if row.get('bridgeEnd') and row.get('nextCapture') and row.get('bridge'):
        for field, a, b in [('captureOverlapMs','nextCapture','nextFrame'),
                            ('inferOverlapMs','nextInfer','nextDecision')]:
            if row.get(a) and row.get(b):
                row[field] = round(max(0, min(row[b],row['bridgeEnd'])-max(row[a],row['bridge'])),3)
    emit(row)


def outcome(team, response, count, reply, role):
    if role.get('task')=='wait':
        return 'wait'
    if type(count) is not int:
        return 'error'
    if team.native_option(role):
        return 'interaction' if count else 'rejected'
    if response and team.team_vision.confirmed_idle(response):
        return 'idle'
    if not response or response.get('parseError') or response.get('rejected') or not response.get('action'):
        return 'invalid'
    if reply and reply.get('detail') and not count:
        return 'rejected'
    return 'sent' if count else 'rejected'


def summary(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[(row['variant'],row['role'])].append(row)
    result = []
    for (name,k), rows in sorted(groups.items()):
        steps = [e for e in rows if e['event']=='step']
        counts = Counter(e.get('status') for e in steps)
        total = len(steps)
        failed = sum(counts[t] for t in ('rejected','invalid','stale','error','cancelled'))
        values = defaultdict(list)
        # Do not sum cycle durations. A prefetched decision can overlap the
        # previous one, and merged files can contain independent sessions.
        elapsed=0.
        measured_steps=measured_inputs=0
        last_step=last_first=start=end=None
        for row in steps:
            index=row.get('step')
            capture,feedback=row.get('capture'),row.get('feedback')
            if (index is None or last_step is None or index<=last_step or
                  (capture is not None and start is not None and capture<start)):
                if start is not None:
                    elapsed+=end-start
                last_first=start=end=None
            last_step=index
            if capture is not None and feedback is not None and feedback>=capture:
                start=capture if start is None else start
                end=feedback if end is None else max(end,feedback)
                measured_steps+=1
                measured_inputs+=row.get('status') in ('sent','interaction')
            first=row.get('firstInput')
            if first is not None:
                if last_first is not None and first>=last_first:
                    values['firstGapMs'].append(round(first-last_first,3))
                last_first=first
        if start is not None:
            elapsed+=end-start
        for e in rows:
            for field,v in e.items():
                if field.endswith('Ms') and type(v) in (float,int):
                    values[field].append(v)
        dist = {}
        for label, series in values.items():
            ordered=sorted(series)
            dist[label]=dict(n=len(ordered), p50=ordered[math.ceil(.5*len(ordered))-1],
                             p95=ordered[math.ceil(.95*len(ordered))-1], positive=sum(v>0 for v in ordered))
        result.append(dict(variant=name,role=k,steps=total,status=counts,
                           observedSeconds=round(elapsed/1000,3),
                           stepsPerSecond=round(measured_steps*1000/elapsed,3) if elapsed else None,
                           sentPerSecond=round(measured_inputs*1000/elapsed,3) if elapsed else None,
                           failures=failed,failureRate=failed/total if total else None,
                           idleRate=counts['idle']/total if total else None,
                           prefetchUsed=sum(bool(r.get('prefetchUsed')) for r in steps),
                           prefetchDiscarded=sum(bool(r.get('prefetchDiscarded')) for r in steps),
                           feedbackKind=Counter(r.get('feedbackKind','unknown') for r in steps),
                           verify=Counter(r['verify'] for r in steps if 'verify' in r),
                           plans=Counter(e['status'] for e in rows if e['event']=='plan'),
                           latency=dist))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('paths',nargs='+')
    opts=parser.parse_args()
    rows=[]
    for path in opts.paths:
        with open(path) as file:
            rows.extend(map(json.loads,file))
    print(json.dumps(summary(rows),indent=2,ensure_ascii=False))
