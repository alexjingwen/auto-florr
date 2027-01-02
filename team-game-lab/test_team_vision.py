import unittest
from unittest.mock import patch, Mock, MagicMock
import sys
import team_vision as v
import florr_actor

class VisionTests(unittest.TestCase):
    def test_actions_are_not_invented(self):
        self.assertIsNone(v.packet(dict(keys_33ms=[['Tab']])))
        self.assertEqual(v.packet(dict(mouse=dict(dx=22,dy=-71))),dict(dx=22,dy=-71,keys=[]))
        self.assertEqual(v.packet(dict(keys_33ms=[['LB'],[]]))['keys'],[['LB'],[]])

    def test_malformed_role_is_isolated(self):
        roles=v.validate_roles('AB',dict(A=dict(task='play',text='goal'),B=None),{'play'})
        self.assertEqual(roles['A']['text'],'goal')
        self.assertEqual(roles['B']['task'],'wait')

    @patch.dict(sys.modules,cv2=MagicMock())
    @patch('team_runtime.check_memory',new=lambda:None)
    @patch('florr_actor.scene_change',new=lambda *_:None)
    @patch('florr_actor.log')
    @patch('team_runtime.infer')
    @patch('florr_status.classify',side_effect=lambda f:'playing' if f=='arena' else 'unknown')
    def test_independent_actor(self, classify, infer, log):
        sys.modules['cv2'].imread.return_value.shape=(800,1200,3)
        frames=dict(A='arena',B='arena')
        live=Mock(pending={},feedback={},stats={k:dict(calls=0,moves=0,attacks=0) for k in frames},
                  pointers={},receipts={},plans=2)
        roles=dict(A=dict(task='play',intent='travel',text='first'),B=dict(task='play',intent='fight',text='second'))
        def decide(k,f,prompt,**kw):
            if k=='B':raise TimeoutError()
            return dict(action=dict(mouse=dict(dx=10,dy=2)))
        infer.side_effect=decide
        move=Mock(return_value=dict(A=dict(sent=True,cursor=[610,402])))
        plan=dict(strategy='solo',brief='act',roles=roles)
        result=florr_actor.turn(live,frames,plan,lambda:frames,move)
        self.assertEqual(set(move.call_args.args[0]),{'A'})
        self.assertEqual(live.stats['A']['moves'],1)
        self.assertIn('TimeoutError',result['inputs']['B'])
        for c in infer.call_args_list:
            k,f,prompt=c.args
            self.assertEqual(f,frames[k]+'.pointer.png')
            self.assertIn(roles[k]['text'],prompt)
        roles['A']['task']='wait'
        infer.side_effect=None
        infer.return_value=dict(action=dict(keys_33ms=[['LB']]))
        move.return_value=dict(B=dict(sent=True,cursor=[600,400]))
        florr_actor.turn(live,frames,plan,lambda:frames,move)
        self.assertEqual(set(move.call_args.args[0]),{'B'})
        infer.return_value=dict(action={})
        move.reset_mock()
        florr_actor.turn(live,frames,plan,lambda:frames,move)
        move.assert_not_called()

    @patch.dict(sys.modules,cv2=MagicMock())
    @patch('florr_actor.log')
    @patch('florr_actor.scene_change',return_value=None)
    @patch('florr_status.classify',return_value='playing')
    @patch('team_runtime.infer')
    def test_hold_and_noncombat_never_send_an_attack(self, infer, classify, change, log):
        sys.modules['cv2'].imread.return_value.shape=(800,1200,3)
        frames={'A':'arena'}
        live=Mock(pending={},feedback={},stats={'A':dict(calls=0,moves=0,attacks=0)},
                  pointers={},receipts={},plans=1)
        move=Mock()
        role=dict(task='play',intent='fight',text='攻击蜜蜂')
        plan=dict(strategy='hold',brief='等待',roles={'A':role})
        report=florr_actor.turn(live,frames,plan,lambda:frames,move)
        self.assertEqual(report['roles']['A'],'wait')
        infer.assert_not_called()
        plan['strategy']='solo'
        role['text']='避开敌人的攻击'
        for intent in ('escape','travel','other',None):
            role['intent']=intent
            for key in ('Space','LB'):
                with self.subTest(intent=intent,key=key):
                    # Reject the whole packet rather than silently editing model input.
                    infer.return_value=dict(action=dict(mouse=dict(dx=8),keys_33ms=[[],[key]]))
                    report=florr_actor.turn(live,frames,plan,lambda:frames,move)
                    self.assertIn('不允许攻击',report['inputs']['A'])
        move.assert_not_called()
        self.assertEqual(live.stats['A']['attacks'],0)

    def test_review_is_deduplicated_and_never_a_demo(self):
        import tempfile,json
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d,patch('shutil.disk_usage',return_value=Mock(free=100*2**30)):
            root=Path(d)
            src=root/'frame'
            src.write_bytes(b'capture')
            result=dict(actor_prompt='goal',raw='idle',action=dict(keys_33ms=[[]]))
            for _ in range(2):
                v.review_sample('puzzle','A',dict(text='goal'),result,src,src,False,root=root)
            paths=list(root.glob('*/sample.json'))
            self.assertEqual(len(paths),1)
            self.assertFalse(json.loads(paths[0].read_text())['eligible_for_imitation'])

    def test_resume_not_forced_by_strategy(self):
        roles=v.validate_roles('AB',dict(A=dict(task='play',text='explore'),
                    B=dict(task='recover',text='rejoin')),{'play','recover','wait'})
        self.assertEqual(roles['B']['task'],'recover')
        self.assertEqual(roles['A']['task'],'play')
