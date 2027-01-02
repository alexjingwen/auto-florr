import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import game_progress as gp
import mc_experiments as lab


class StateTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.file=self.root/'progress'/'state.json'
        self.identity=gp.scope('demo','world','A','task')
        self.p=gp.Progress(self.file,self.identity)
        self.before=dict(life=0,health=18,inventory=[('resource',3)])
        self.after=dict(self.before,inventory=[('tool',1),('resource',1)])
        self.proof=dict(name='tool',kind='craft')

    def save(self):
        self.p.update(self.before,self.after,action='make tool',goal='verify tool',verified=self.proof)
        self.p.save(force=True)
        return gp.Progress(self.file,self.identity)

    def test_proof_requires_inventory_change(self):
        p=self.save()
        self.assertEqual(p.data['milestones'],[dict(step=1,item='tool',kind='craft')])
        self.assertEqual(p.data['changes'][0]['delta'],dict(resource=-2,tool=1))
        p.update(self.after,self.after,action='unverified',verified=dict(name='other',kind='craft'))
        self.assertEqual(len(p.data['milestones']),1)

    def test_reconnect_and_stale_plan(self):
        p=self.save()
        self.assertEqual(p.context(self.after)['上次意图待复核'],'verify tool')
        for live in (dict(self.after,life=1),self.before,dict(self.after,inventory=None)):
            self.assertNotIn('上次意图待复核',p.context(live))
        p.update(self.after,dict(self.before,life=1),goal='bad',failure='dead')
        self.assertFalse(p.data['pending'])
        self.assertFalse(p.data['failures'])
        self.assertTrue(p.data['changes'][-1]['respawn'])

    def test_roles_missions_worlds_isolated(self):
        self.save()
        for key in self.identity:
            self.assertFalse(gp.Progress(self.file,dict(self.identity,**{key:'other'})).data)
        with patch.dict(os.environ,AUTOPLAY_PROGRESS='0'):
            self.assertIsNone(self.p.context(self.after))

    def test_backup_after_partial_json(self):
        p=self.save()
        p.update(self.after,self.after,goal='next')
        p.save(force=True)
        self.file.write_text('{"schema":')
        self.assertEqual(gp.Progress(self.file,self.identity).data['step'],1)
        self.assertFalse(self.file.stat().st_mode & 0o077)

    def test_bounded_and_recovered(self):
        p=self.save()
        for i in range(100):
            p.update(self.after,self.after,action='retry',failure='no path at (20, 0, 13)')
        p.save(force=True)
        q=gp.Progress(self.file,self.identity)
        self.assertEqual(q.data['step'],101)
        self.assertEqual(len(q.data['failures']),4)
        self.assertNotIn('20, 0, 13',str(q.context(self.after)))
        self.assertGreater(q.data['repetitions'],90)
        q.data['updated']-=86400
        self.assertNotIn('历史失败',q.context(self.after))

    def test_policy_prompt_and_token_budget(self):
        import policy56
        p=self.save()
        s=dict(self.after,progress_context=p.context(self.after))
        obs=policy56.describe(s,'task',{},dict(tool=1),[],None,[])
        calls=[]
        def post(route, data):
            if route=='apply-template':
                calls.append(data['messages'][-1]['content'])
                return {'prompt':calls[-1]}
            return dict(tokens=[0]*(3901 if len(calls)==1 else 100))
        with patch.object(policy56,'post',side_effect=post):
            ids=policy56.context('minecraft',obs,['等待观察'])
        self.assertIn('verify tool',calls[0])
        self.assertNotIn('verify tool',calls[1])
        self.assertEqual(len(ids),100)

    def test_prompt_fallback(self):
        import team_mc
        p=self.save()
        s=dict(self.after,progress_context=p.context(self.after),options=[],safety={},pos={'x':1,'y':2,'z':3})
        with patch.dict(os.environ,AUTOPLAY_QWEN_GRPO='0'), patch.object(team_mc.team_vision,'assignments',return_value={}) as req:
            team_mc.plan({'A':dict(path='unused',state=s)},[],knowledge={})
        self.assertIn('verify tool',str(req.call_args.args[2]['A']['进度记录']))

    def test_two_sessions_reuse_evidence_without_replaying_action(self):
        import team_mc as mc
        from contextlib import ExitStack
        from unittest.mock import Mock
        s=dict(self.after,gameMode='survival',pos={'x':0,'y':0,'z':0},yaw=0,food=20,options=[],safety={})
        bot=Mock()
        bot.render_view.return_value=dict(state=s,path='unused')
        bot._request.return_value={'data':s}
        seen=[]
        def choose(views,*args,**kw):
            seen.append(views['A']['state'].get('progress_context'))
            return {'A':dict(task='wait',text='本次验证',verify='等待新的可观察信号')}
        with ExitStack() as stack:
            def fake(obj,key,result):
                stack.enter_context(patch.object(obj,key,return_value=result))
            fake(mc,'admission',(False,0))
            fake(mc.mc_controller,'start',bot)
            fake(mc.team_runtime,'check_memory',None)
            fake(mc,'publish_view',None)
            fake(mc.game_context,'previous',[])
            fake(mc,'recent_feedback',[])
            fake(mc,'visited',[])
            fake(mc.qwen,'BackgroundGuide',None)
            fake(mc.mc_guide,'guide_snapshot',None)
            fake(mc.game_knowledge,'context',{})
            fake(mc.game_skill,'load',('test',))
            fake(mc.team_vision,'log',None)
            stack.enter_context(patch.object(mc,'plan',side_effect=choose))
            stack.enter_context(patch.object(gp,'minecraft',side_effect=lambda *a:gp.Progress(self.file,self.identity)))
            for _ in range(2):
                mc.run(1,1,25565)
        self.assertIsNone(seen[0])
        self.assertEqual(seen[1]['上次意图待复核'],'等待新的可观察信号')
        self.assertEqual(gp.Progress(self.file,self.identity).data['step'],2)
        bot.apply.assert_not_called()

    def test_tail_and_no_cross_run_image(self):
        r=self.root/'run'
        r.mkdir()
        (r/'start.json').write_text(json.dumps(dict(start='test',mission='task',model='q',goal=24000)))
        row=dict(current=self.before,after=self.after,cmd='tool',decision={'goal':'verify tool'},t=1,end=2,
                 i=1,kind='craft',name='tool',ok=True,status='executed',secret='MUST_NOT_EXPORT')
        log=r/'turn.jsonl'
        log.write_text(json.dumps(row))
        out=self.root/'web'
        p=lab.Publisher(out)
        spec=dict(id='example',title='test',path=str(r))
        self.assertEqual(p.snapshot(spec)['rounds'],0)
        with log.open('a') as f:f.write('\n')
        d=p.snapshot(spec)
        self.assertEqual(d['state']['step'],1)
        self.assertEqual(p.snapshot(spec)['rounds'],1)
        self.assertNotIn('MUST_NOT_EXPORT',(out/'example/turns.json').read_text())
        self.assertFalse(d['frame'])
        with self.assertRaises(ValueError):
            p.snapshot(dict(spec,id='../other'))

    def test_clock_and_vision_boundaries(self):
        r=lab.Records(self.root,dict(start='example',mission='test'))
        r.waiting=[(0.5,'first'),(2.5,'gap'),(3.2,'second')]
        r.rows=[dict(begin=0,t=1)]
        r.associate()
        r.rows.append(dict(begin=3,t=4))
        r.associate()
        self.assertEqual([x['frame'] for x in r.rows],['first','second'])
        self.assertEqual(r.waiting,[])


if __name__=='__main__':
    unittest.main()
