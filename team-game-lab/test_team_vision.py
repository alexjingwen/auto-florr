import unittest
from unittest.mock import patch, Mock, MagicMock
import sys
import team_vision as v
import florr_actor
import team_plan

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
    @patch('florr_actor.log')
    @patch('team_runtime.infer')
    @patch('florr_status.classify',side_effect=lambda f:'playing' if f=='arena' else 'unknown')
    def test_independent_actor(self, classify, infer, log):
        sys.modules['cv2'].imread.return_value.shape=(800,1200,3)
        frames=dict(A='arena',B='arena')
        live=Mock(pending={},feedback={},stats={k:dict(calls=0,moves=0,attacks=0) for k in frames},
                  pointers={},receipts={},plans=2)
        roles=dict(A=dict(task='play',text='first',intent='explore'),
                   B=dict(task='play',text='second',intent='attack'))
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

    @patch('qwen_planner.send_plan')
    def test_live_intent_and_hold_are_consistent(self, send):
        frames=dict.fromkeys('AB',__file__)
        play=dict(task='play',text='清除蜜蜂',intent='attack',focus='wide')
        wait=dict(task='wait',text='等待',intent='none',focus='wide')
        send.return_value=dict(strategy='hold',roles=dict(A=play,B=wait),guide=0,brief='等待')
        plan=team_plan.live_decision(frames,{}, {})
        self.assertTrue(all(role['task']=='wait' for role in plan['roles'].values()))
        schema=send.call_args.args[0]['response_format']['json_schema']['schema']
        role_schema=schema['properties']['roles']['properties']['A']
        self.assertIn('intent',role_schema['required'])
        self.assertIn('avoid',role_schema['properties']['intent']['enum'])
        send.return_value=dict(strategy='hunt',roles=dict(A=play,B=dict(play,intent='none')),guide=0,brief='战斗')
        plan=team_plan.live_decision(frames,{}, {})
        self.assertEqual(plan['strategy'],'solo')
        self.assertEqual(plan['roles']['A']['intent'],'attack')
        self.assertEqual(plan['roles']['B']['task'],'wait')

    @patch.dict(sys.modules,cv2=MagicMock())
    @patch('florr_actor.log')
    @patch('florr_status.classify',return_value='playing')
    @patch('team_runtime.infer')
    def test_avoid_and_hold_reject_attack_inputs(self, infer, classify, log):
        sys.modules['cv2'].imread.return_value.shape=(800,1200,3)
        frames=dict(A='arena')
        live=Mock(pending={},feedback={},stats=dict(A=dict(calls=0,moves=0,attacks=0)),
                  pointers={},receipts={},plans=1)
        role=dict(task='play',intent='avoid',text='避开左侧敌人的攻击，抵达右方空地')
        plan=dict(strategy='solo',roles=dict(A=role),brief='避险')
        move=Mock()
        for key in ('Space','LB'):
            live.receipts=dict(A=dict(dx=10,dy=0,keys=[]))
            infer.return_value=dict(action=dict(keys_33ms=[[key]]))
            report=florr_actor.turn(live,frames,plan,lambda:frames,move)
            self.assertIn(role['text'],infer.call_args.args[2])
            self.assertIn('不允许攻击',report['inputs']['A'])
        infer.reset_mock()
        florr_actor.turn(live,frames,dict(plan,strategy='hold'),lambda:frames,move)
        infer.assert_not_called()
        move.assert_not_called()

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
