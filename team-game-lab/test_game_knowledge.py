import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
import actor_priority
import game_knowledge as kb
import team_mc
import florr_actor

class Knowledge(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'test.sqlite3'
        self.db=kb.connect(self.path)
        self.addCleanup(self.db.close)
        self.change=dict(op='add',target='',condition='condition',claim='observation',verify='test',
                         evidence=['session'],related=[])
    def learn(self,n,**override):
        with patch('qwen_planner.send_plan',return_value=dict(changes=[dict(self.change,**override)])) as q:
            result=kb.maintain(self.db,'test',dict(session=dict(kind='aggregate',counts={'a':n})))
            if result!='unchanged':
                self.assertFalse(q.call_args.kwargs['screen'])
            else: q.assert_not_called()
            return result
    def test_history(self):
        self.learn(1)
        self.assertEqual(self.learn(1),'unchanged')
        a=kb.snapshot('test',self.path)
        self.assertEqual(kb.snapshot('other',self.path)['nodes'],{})
        self.learn(2,op='revise',target='n1.0',claim='revised')
        self.assertEqual(kb.snapshot('test',self.path)['nodes']['n1.0']['claim'],'revised')
        self.learn(3,op='retire',target='n1.0')
        self.assertEqual(kb.snapshot('test',self.path)['nodes'],{})
        self.assertEqual(kb.snapshot('test',self.path,1),a)
        with patch.object(kb,'DB',self.path),patch.dict(os.environ,AUTOPLAY_KB_TEST='1'):
            self.assertEqual(kb.context('test')['digest'],a['digest'])
    def test_reject(self):
        for bad in [dict(evidence=[]),dict(evidence=['bogus']),dict(related=['bogus']),dict(op='revise',target='bogus')]:
            with self.assertRaises(ValueError): self.learn(1,**bad)
        self.assertEqual(kb.snapshot('test',self.path)['version'],0)
        self.assertEqual(self.db.execute('select count(*) from rejected').fetchone()[0],4)
    def test_corruption(self):
        self.learn(1)
        with self.db:self.db.execute("update revisions set answer='{}'")
        with self.assertRaises(ValueError):kb.snapshot('test',self.path)
    def test_pinned_fail_closed(self):
        with self.assertRaises(ValueError):kb.snapshot('test',self.path,4)
        with patch.dict(os.environ,AUTOPLAY_KB_TEST='off'):
            self.assertEqual(kb.context('test'),{})

class Priority(unittest.TestCase):
    def test_interruption(self):
        done=threading.Event()
        self.addCleanup(done.set)
        bot=Mock()
        bot._request.return_value=dict(data=dict(health=15,gameMode='survival',safety=dict(enemy='skeleton')))
        result=team_mc.responsive_plan(lambda:done.wait(4),{'A':bot},{})
        self.assertTrue(result['A']['urgent'])
        self.assertFalse(done.is_set())
        self.assertNotIn('route',result['A'])
        bot.apply.assert_not_called()
    def test_no_risk(self):
        self.assertFalse(actor_priority.danger('minecraft',dict(gameMode='creative',health=1)))
        self.assertFalse(actor_priority.danger('florr',dict(hp=.8,bars=[])))
        self.assertTrue(actor_priority.danger('florr',dict(hp=.8,bars=[]),dict(hp=1)))
    def test_field_alert(self):
        import numpy as np,cv2
        with tempfile.TemporaryDirectory() as d:
            frame=str(Path(d)/'frame.png')
            cv2.imwrite(frame,np.zeros((512,800,3),np.uint8))
            plan=dict(roles=dict(A=dict(task='play',intent='fight',text='OLD',guideNote='GUIDE')),strategy='solo',guide=1,brief='Q')
            live=Mock(pending={},feedback={},stats={'A':dict(calls=0,moves=0,attacks=0)},pointers={},receipts={},plans=1)
            move=Mock(return_value={'A':dict(sent=True,cursor=[415,256])})
            with patch('florr_actor.field_risk',return_value=dict(hp=.3,bars=[])),patch('florr_status.classify',return_value='playing'),patch('florr_actor.log'),patch('team_runtime.check_memory'),patch('team_runtime.infer',return_value=dict(action=dict(mouse=dict(dx=15,dy=0)))) as infer:
                report=florr_actor.turn(live,{'A':frame},plan,lambda:{'A':frame},move)
                self.assertNotIn('GUIDE',infer.call_args.args[2])
                self.assertNotIn('OLD',infer.call_args.args[2])
                self.assertIn([0,0],infer.call_args.kwargs['steering']['moves'])
                self.assertEqual(report['guideApplied'],[])
                self.assertIn('A',report['urgent'])
                self.assertEqual(move.call_args.args[0]['A']['dx'],round(15*800/640))
                self.assertEqual(plan['roles']['A']['text'],'OLD')
    def test_idle_cannot_recenter(self):
        with patch('team_runtime.infer',return_value=dict(action=dict(mouse=dict(dx=0,dy=0)))) as infer:
            answer=actor_priority.infer('florr','A','frame',actor_priority.local_goal(['风险']),400)
            self.assertFalse(answer['radial'])
            opts=infer.call_args.kwargs['steering']
            self.assertTrue(opts['uniform'])
            moves=opts['moves']
            self.assertEqual(len(moves),17)
            for x,y in moves[1:]:
                self.assertIn([-x,-y],moves)
                self.assertNotEqual(x,0)
                self.assertNotEqual(y,0)
    def test_recheck_can_still_decline(self):
        with patch('team_runtime.infer',return_value=dict(action=dict(mouse=dict(dx=0,dy=0)),diagnostics=dict(selected=False))) as infer:
            result=actor_priority.infer('florr','A','frame',dict(actor_priority.local_goal(['风险']),recheck=True),400)
            self.assertFalse(result['radial'])
            self.assertEqual(result['action']['mouse']['dx'],0)
            self.assertNotIn([0,0],infer.call_args.kwargs['steering']['moves'])
    def test_normal_role_preserved(self):
        bot=Mock()
        bot._request.return_value=dict(data=dict(health=15,gameMode='survival',safety={}))
        role={'A':dict(task='play',text='chosen')}
        self.assertEqual(team_mc.responsive_plan(lambda:role,{'A':bot},{}),role)
    def test_mc_waiting_slot(self):
        states=dict(A=dict(gameMode='survival',health=10),B=dict(gameMode='survival',health=15))
        result=team_mc.emergency_roles(states,{'health':{'A':15,'B':15}})
        self.assertEqual(result['B']['task'],'wait')
        self.assertTrue(result['A']['urgent'])
    def test_new_risk_blocks_old_packet(self):
        import numpy as np,cv2
        with tempfile.TemporaryDirectory() as d:
            frame=str(Path(d)/'frame.png')
            cv2.imwrite(frame,np.zeros((512,800,3),np.uint8))
            plan=dict(roles=dict(A=dict(task='play',intent='travel',text='OLD')),strategy='solo',guide=1,brief='Q')
            live=Mock(pending={},feedback={},stats={'A':dict(calls=0,moves=0,attacks=0)},pointers={},receipts={},plans=1)
            move=Mock()
            with patch('florr_actor.field_risk',side_effect=[dict(hp=1,bars=[]),dict(hp=.25,bars=[])]),patch('florr_status.classify',return_value='playing'),patch('florr_actor.log'),patch('team_runtime.infer',return_value=dict(action=dict(mouse=dict(dx=15,dy=0)))):
                report=florr_actor.turn(live,{'A':frame},plan,lambda:{'A':frame},move)
                move.assert_not_called()
                live.alert.set.assert_called_once()
                self.assertIn('风险变化',report['inputs']['A'])
