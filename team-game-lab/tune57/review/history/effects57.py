"""Private per-run, per-actor aggregates. Never expose a position, target, key or route."""
from collections import Counter,deque
from math import hypot,isfinite

class Window:
    def __init__(self):
        self.life=None
        self.recent=deque(maxlen=40)

    def see(self,slot,state,event):
        def at(k):
            return (event.get(k) or {}).get(slot)
        life=state.get('life')
        if life is None or self.life!=life:
            self.recent.clear()
        self.life=life
        receipt=at('results') or {}
        if life is None or receipt.get('status')=='respawned':
            self.recent.clear()
            return
        start,end=at('start'),at('end')
        if not all(isinstance(p,dict) and all(type(p.get(k))in (float,int)and isfinite(p[k])for k in 'xz') for p in (start,end)):
            self.recent.clear()
            return
        role=at('roles')or{}
        label=(role.get('route')or{}).get('kind')or ('即时应对' if role.get('urgent')else '自主机动' if role.get('delegated')else role.get('task',''))
        status=receipt.get('status')
        self.recent.append(((start['x'],start['z']),(end['x'],end['z']),label,
            int(bool(at('inputs'))),int(isinstance(status,dict)and status.get('ok')is False),int(bool(receipt.get('delta')))))

    def snapshot(self,state):
        if not self.recent or state.get('life')!=self.life:
            return {}
        a,b=self.recent[0][0],self.recent[-1][1]
        def dist(u,v):return hypot(u[0]-v[0],u[1]-v[1])
        return dict(最近步数=len(self.recent),动作帧数=dict(Counter(r[2]for r in self.recent)),
            有输入步数=sum(r[3]for r in self.recent),失败回执数=sum(r[4]for r in self.recent),
            库存变化步数=sum(r[5]for r in self.recent),各步水平位移总和=round(sum(dist(r[0],r[1])for r in self.recent),2),
            首尾水平净位移=round(dist(a,b),2))
