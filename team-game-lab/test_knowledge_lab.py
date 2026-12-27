import os,json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import game_knowledge as kb
import team_vision

class Lab(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.source={'w':{'kind':'web'}}
        self.node=dict(op='add',target='',condition='empty',claim='claim',goal='collect wood',
            verify='wood count',exception='danger',fallback='move',support='hypothesis',evidence=['w'],related=[])
    def test_partial_or_wrong_source(self):
        for mode in ('partial','foreign','support'):
            node=dict(self.node)
            if mode=='partial': del node['goal']
            elif mode=='foreign': node['evidence']=['x']
            else: node['support']='absolute'
            with self.assertRaises(ValueError): kb.apply({},self.source,dict(changes=[node]),1)
    def test_legacy_replay(self):
        for keys in (kb.CORE,kb.CORE|kb.DETAIL):
            node={k:self.node[k] for k in keys}
            self.assertEqual(kb.apply({},self.source,dict(changes=[node]),1)['n1.0']['verify'],'wood count')
    def test_isolation(self):
        p=self.root/'.dsh/team-game/knowledge-trial.json'
        p.parent.mkdir(parents=True)
        with patch.object(Path,'home',return_value=self.root),patch.dict(os.environ,{},clear=True),patch.object(kb,'snapshot',return_value=None) as snap:
            for delta in (-5,100):
                p.write_text(json.dumps(dict(games={'minecraft':[dict(id='n')]},expires=time.time()+delta)))
                self.assertEqual(bool(kb.context('minecraft')),delta>0)
            os.environ['AUTOPLAY_KB_MINECRAFT']='2'
            self.assertFalse(kb.context('minecraft'))
            snap.assert_called_with('minecraft',version=2)
    def test_binding(self):
        f=self.root/'test'
        f.write_bytes(b'local stub')
        state={'gameMode':'survival','health':16,'知识库参考':dict(nodes=[dict(self.node,id='N')])}
        for label,expected in [('N | empty → collect wood','N'),('bad','none')]:
            answer=dict(A=dict(text='go',node=label,verify='count',fallback='stop',evidence='test'))
            with patch('qwen_planner.send_plan',return_value=answer),patch.dict(os.environ,AUTOPLAY_QWEN='1'):
                r=team_vision.assignments('minecraft',{'A':f},{'A':state},[],'test',destinations={'A':['go']})
                self.assertEqual((r['A']['task'],r['A']['node']),('play',expected))
    def test_admission_is_scoped_and_expires(self):
        import team_mc
        p=self.root/'turns'
        row=dict(scope='x',time=90,game='minecraft',safety=dict(A=dict(night=True)))
        with patch.object(time,'time',return_value=100):
            p.write_text(json.dumps(row))
            self.assertEqual(team_mc.admission('x','A',p),(True,0))
            self.assertEqual(team_mc.admission('other','A',p),(False,0))
            row.update(results=dict(A=dict(status='respawned')))
            p.write_text(json.dumps(row))
            self.assertEqual(team_mc.admission('x','A',p),(True,50))
            self.assertEqual(team_mc.admission('x','B',p),(False,0))
        with patch.object(time,'time',return_value=400):
            self.assertEqual(team_mc.admission('x','A',p),(False,0))
    def test_symmetric_collision_filter(self):
        import action_memory as m
        for direction in 'WASD':
            choices=m.steering_paths(dict(vocabulary='locomotion',clearance={direction:'头部受阻'}))
            self.assertTrue(all(direction not in c.split(m.SEP)[1].split() for c in choices))
            self.assertTrue(any(c.split(m.SEP)[1]=='' for c in choices))
        trapped=m.steering_paths(dict(vocabulary='locomotion',clearance=dict.fromkeys('WASD','无安全地面'),recheck=True))
        self.assertEqual(len(trapped),2)
    def test_only_independent_field_role_survives(self):
        from team_live import unaffected_plan
        plan=dict(strategy='solo',roles=dict(A=dict(task='play'),B=dict(task='play')))
        fixed=unaffected_plan(plan,{'A'})
        self.assertEqual(fixed['roles']['A']['task'],'wait')
        self.assertEqual(fixed['roles']['B']['task'],'play')
        self.assertEqual(plan['roles']['A']['task'],'play')
        self.assertIsNone(unaffected_plan(dict(plan,strategy='hunt'),{'A'}))
        self.assertIsNone(unaffected_plan(plan,{'A','B'}))
        plan['roles']['A']['task']='recover'
        self.assertIsNone(unaffected_plan(plan,{'B'}))
    def test_stationary_jump_stays_available_in_water(self):
        import action_memory as m
        req=dict(vocabulary='locomotion',clearance={'W':'可登台阶'},recheck=True,hurtRetry=True)
        for dry in (False,True):
            moves=[c.split(m.SEP)[1] for c in m.steering_paths(dict(req,dry=dry))]
            self.assertEqual('Space' in moves,not dry)
            self.assertIn('W Space',moves)
