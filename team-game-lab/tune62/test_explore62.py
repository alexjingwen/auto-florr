import unittest,ast,os
from pathlib import Path
import numpy as np
import team_mc
def sampler(path):
    # Exercise the exact sampler on CPU, without starting another MLX model.
    fn=next(f for f in ast.parse(path.read_text()).body if isinstance(f,ast.FunctionDef) and f.name=='posterior')
    ns={'np':np}
    exec(compile(ast.Module(body=[fn],type_ignores=[]),str(path),'exec'),ns)
    return ns['posterior']
class Probe(unittest.TestCase):
    def test_distribution(self):
        f=sampler(Path(team_mc.__file__).parent/'visual_policy44.py')
        y=np.array([[-.1,0.,30.,-5.,10.]])
        self.assertEqual(f(y,0,8),(2,{}))
        a=[f(y,1,i) for i in range(512)]
        self.assertEqual(a[387],f(y,1,387))
        self.assertAlmostEqual(a[0][1]['top_probability'],.55,places=5)
        self.assertTrue(230<sum(z[0]==2 for z in a)<330)
    def test_context(self):
        from copy import deepcopy
        pos=dict(x=1.,y=1.,z=1.)
        state=dict(life=0,health=20,pos=pos,safety={'oxygen':0})
        role=dict(task='play',urgent=True)
        rows=[dict(roles={'A':role},packets={'A':{'keys':[['a']]}},observedRisk={'A':state},start={'A':pos},end={'A':pos}) for _ in range(3)]
        def check(s=state,r=role,p=rows):return team_mc.stagnant_feedback('A',s,r,p)
        self.assertTrue(check())
        for s in [dict(state,life=2),dict(state,pos=dict(pos,z=1.2)),dict(state,activeWindow='test'),dict(state,safety={'oxygen':4})]:self.assertFalse(check(s))
        self.assertFalse(check(r={'task':'wait'}))
        for k in ['LB','RB','MB']:
            q=deepcopy(rows)
            for row in q:row['packets']['A']['keys']=[[k]]
            self.assertFalse(check(p=q))
