import math
import unittest
from unittest.mock import patch

import team_mc as mc
import team_vision as vision
import florr_actor


def corridor(yaw=0):
    blocks = []
    for z in (-3,-2,-1,1,2,3):
        for y in (-1,0,1):
            name = 'stone' if y == -1 else 'air'
            blocks.append(dict(x=0,y=y,z=z,name=name))
    return dict(blocks=blocks,yaw=yaw)


class ExplorationTests(unittest.TestCase):
    def test_unknown_or_blocked_is_not_a_route(self):
        self.assertEqual(mc.destinations({}),[])
        state = corridor()
        for b in state['blocks']:
            if b['y']==1 and b['z']<0:
                b['name']='dirt'
        self.assertEqual(mc.destinations(state),['后方连续3格空地'])
        self.assertEqual(mc.destinations(state,'前'),['后方连续3格空地'])
        state['yaw']=math.pi/2
        self.assertEqual(mc.destinations(state),['左方连续3格空地'])

    def test_no_immediate_reversal_or_fake_progress(self):
        self.assertEqual(mc.destinations(corridor(),'后'),['后方连续3格空地'])
        a=dict(x=1,z=2)
        b=dict(x=4,z=6)
        self.assertEqual(mc.displacement(a,b),5)
        self.assertEqual(mc.displacement(a,a),0)
        self.assertIsNone(mc.displacement(None,b))
        step=dict(roles=dict(A=dict(task='play',text='前方连续3格空地')),
                  start=dict(A=a),end=dict(A=a))
        self.assertIsNone(mc.last_direction([step],'A'))

    @patch('team_mc.qwen.send_plan')
    def test_stale_goal_rejected(self,send):
        send.return_value=dict(A=dict(task='play',text='钻进墙洞'))
        self.assertEqual(mc.plan(dict(A=dict(state=corridor(),path=__file__)),[])['A']['task'],'wait')
        send.return_value=dict(A=dict(task='play',text='后方连续3格空地'))
        self.assertEqual(mc.plan(dict(A=dict(state=corridor(),path=__file__)),[])['A']['task'],'play')


class ModelTests(unittest.TestCase):
    @patch('team_runtime.infer')
    def test_lobby_prompt_never_generates_a_click_on_its_own(self,infer):
        infer.return_value=dict(action=dict(keys_33ms=[[]]*6))
        role=dict(task='enter',text='进入游戏')
        response=florr_actor.predict('B','page.png',role)
        self.assertFalse(any(response['action']['keys_33ms']))
        self.assertFalse(infer.call_args.kwargs['adaptive'])
        self.assertEqual(response['actor_prompt'],role['text'])

    @patch('team_runtime.infer')
    def test_florr_hints_are_game_local(self,infer):
        infer.return_value=dict(action={})
        role=dict(task='play',text='点亮目标')
        response=vision.predict('A','p.png',role,pointer=[10,10],previous='模型未输出输入')
        self.assertNotIn('花朵',response['actor_prompt'])
        self.assertEqual(infer.call_count,1)

    @patch('team_runtime.infer')
    def test_only_retry_empty_gameplay_once(self,infer):
        infer.return_value=dict(action=dict(keys_33ms=[[]]*6))
        role=dict(task='play',text='攻击蜜蜂')
        response=florr_actor.predict('A','p.png',role,idle=True)
        self.assertEqual(infer.call_count,2)
        self.assertFalse(any(response['action']['keys_33ms']))


class ProgressFeedbackTests(unittest.TestCase):
    def test_attack_without_progress_is_per_actor(self):
        import team_plan
        recent = [dict(roles=dict(A='play',B='play'),score=dict(A=30,B=i),
                       inputs=dict(A=dict(dx=0,dy=0,keys=[['Space']]), B='empty'))
                  for i in range(3)]
        self.assertEqual(team_plan.stalled_roles('AB',recent),['A'])
        recent[-1]['inputs']['A']['dx'] = 14
        self.assertEqual(team_plan.stalled_roles('AB',recent),[])
        recent[-1]['inputs']['A']['dx'] = 0
        recent[-1]['roles']['A'] = 'recover'
        self.assertEqual(team_plan.stalled_roles('AB',recent),[])

    def test_obscured_or_ambiguous_button(self):
        from unittest.mock import Mock
        import sys
        cv=Mock()
        image=Mock(shape=(850,1380,3))
        candidate=(610,500,150,40,4800)
        with patch.dict(sys.modules,cv2=cv):
            cv.connectedComponentsWithStats.return_value=(None,None,[(),candidate])
            button = florr_actor.visible_button(image,'recover','unknown','绿色继续')
            self.assertEqual(button,('继续',610,500,150,40))
            self.assertIsNone(florr_actor.visible_button(image,'recover','afk','继续'))
            cv.connectedComponentsWithStats.return_value=(None,None,[(),candidate,candidate])
            self.assertIsNone(florr_actor.visible_button(image,'recover','unknown','继续'))

    def test_walk_requires_clearance_and_actual_progress(self):
        state=corridor()
        state.update(health=20,pos=dict(x=1,z=1))
        start=dict(x=1,z=0)
        role=dict(task='play',text='Explore',route=dict(direction='后',climb=False))
        self.assertTrue(mc.continue_walk(role,1,start,state))
        self.assertFalse(mc.continue_walk(role,1,state['pos'],state))
        self.assertFalse(mc.continue_walk(role,0,start,state))
        state['health']=6
        self.assertFalse(mc.continue_walk(role,1,start,state))

    def test_step_needs_overhead_clearance(self):
        state=corridor()
        for b in state['blocks']:
            if b['z']==1 and b['y']==0:
                b['name']='stone'
        self.assertNotIn('后方高一格平台',mc.destinations(state))
        state['blocks'] += [dict(x=0,y=2,z=z,name='air') for z in (0,1)]
        self.assertIn('后方高一格平台',mc.destinations(state))

    def test_pulsing_button_keeps_its_center(self):
        before=('继续',621,491,141,38)
        self.assertTrue(vision.same_button(before,('继续',623,493,138,35)))
        self.assertFalse(vision.same_button(before,('继续',643,493,138,35)))
        self.assertFalse(vision.same_button(before,('开始',623,493,138,35)))
        self.assertFalse(vision.same_button(before,None))

    @patch('team_runtime.infer')
    def test_idle_never_implies_click(self,infer):
        infer.return_value=dict(action=dict(keys_33ms=[[]]*6))
        for x in (840,700):
            out=vision.predict('A','a.png',dict(task='recover',text='返回'),pointer=[x,510],size=[1200,800])
            self.assertFalse(any(out['action']['keys_33ms']))
            self.assertNotIn('LB',out['actor_prompt'])
        self.assertEqual(infer.call_count,2)


class SharedActorTests(unittest.TestCase):
    @patch('team_runtime.infer')
    def test_unregistered_game_needs_no_specific_prompt(self,infer):
        role=dict(task='play',text='Collect the flag')
        infer.return_value=dict(action=dict(keys_33ms=[['Up']]))
        response=vision.predict('C','capture.png',role,previous={'sent':False})
        self.assertEqual(infer.call_count,1)
        self.assertIn(role['text'],response['actor_prompt'])
        self.assertNotIn('Space',response['actor_prompt'])
        self.assertEqual(vision.packet(response['action'])['keys'],[['ArrowUp']])
        vision.predict('C','capture.png',dict(task='wait',text='wait'))
        self.assertEqual(infer.call_count,1)

    @patch('team_runtime.infer')
    def test_action_protocol_across_web_games(self,infer):
        import team_web
        cases={'lights':[['Space']], 'mine':[['LB']], 'runner':[['Down']],
               'coord':[['LB']], 'target':[['LB']], 'dock':[['LB'],['LB'],[]]}
        for game,keys in cases.items():
            with self.subTest(game=game):
                infer.reset_mock()
                infer.side_effect=[dict(action=dict(keys_33ms=[[]])),
                                   dict(action=dict(keys_33ms=keys,mouse=dict(dx=8,dy=-12)))]
                result=vision.predict('C','frame.png',dict(task='play',text='goal'),
                                      previous=dict(sent=False),controls=team_web.GOALS[game])
                self.assertEqual(infer.call_count,2)
                cmd=team_web.command(game,result)
                self.assertEqual((cmd['dx'],cmd['dy']),(8,-12))
                self.assertEqual(cmd['keys'],[['ArrowDown']] if game=='runner' else keys)
                self.assertNotIn('花朵',result['actor_prompt'])

    @patch('team_runtime.infer')
    def test_idle_retry_requires_valid_action_evidence(self,infer):
        empty = dict(keys_33ms=[[]]*6)
        raw = '<|action_start|>0 0 0' + '<|action_sep|>'*6 + '<|action_end|>'
        for res in (dict(action={}), dict(action=dict(keys_33ms=[])),
                    dict(action=empty,parseError='timeout'), dict(action=empty,rejected=True),
                    dict(action=empty,raw='malformed'), dict(action=empty,raw=None),
                    dict(action=empty,raw=raw.replace('0 0 0','1 0 0'))):
            with self.subTest(res=res):
                infer.reset_mock()
                infer.return_value=res
                vision.infer_step('A','test.png','go',retry_prompt='retry')
                self.assertEqual(infer.call_count,1)
        self.assertTrue(vision.confirmed_idle(dict(action=empty,raw=raw)))

    @patch('team_runtime.infer')
    def test_malformed_or_blocked_actions_are_not_retried(self,infer):
        for invalid in (None,dict(keys_33ms=[['Ctrl','w']]),dict(mouse=dict(wheel=1))):
            infer.reset_mock()
            infer.return_value=dict(action=invalid)
            vision.infer_step('C','page.png','go',retry_prompt='retry')
            self.assertEqual(infer.call_count,1)

    @patch('team_runtime.infer')
    def test_alignment_is_independent_of_language_and_trigger_words(self,infer):
        infer.return_value=dict(action=dict(keys_33ms=[[]]*6))
        vision.predict('B','page.png',dict(task='recover',text='label LB'))
        self.assertEqual(infer.call_count,1)
        vision.predict('B','page.png',dict(task='recover',text='Confirm'))
        self.assertEqual(infer.call_count,2)

    def test_route_metadata_survives_translation(self):
        role=dict(task='play',text='Cross the clearing',
                  route=dict(direction='后',climb=False))
        self.assertEqual(mc.last_direction([dict(roles=dict(A=role))],'A'),'后')
        self.assertIsNone(mc.last_direction([dict(roles=dict(A=dict(task='play',text='前方空地')))],'A'))

    def test_observed_failure_expires_on_position_or_heading_change(self):
        pos=dict(x=2,y=4,z=1)
        state=dict(corridor(),pos=pos)
        entry=dict(start=dict(A=pos),end=dict(A=pos),heading=dict(A=0),inputs=dict(A=1),
                   roles=dict(A=dict(task='play',route=dict(direction='前',climb=False))))
        history=[entry,entry]
        blocked=mc.blocked_directions(history,'A',state)
        self.assertEqual(blocked,{'前'})
        self.assertEqual(list(mc.routes_for(state,'前',blocked)),['后方连续3格空地'])
        self.assertFalse(mc.blocked_directions(history,'B',state))
        self.assertFalse(mc.blocked_directions(history,'A',dict(state,yaw=1)))
        self.assertFalse(mc.blocked_directions(history,'A',dict(state,pos=dict(pos,x=3))))
        self.assertFalse(mc.blocked_directions([entry],'A',state))

    def test_only_dispatched_steps_can_block_a_route(self):
        pos=dict(x=2,y=4,z=1)
        state=dict(corridor(),pos=pos)
        step=dict(start=dict(A=pos),end=dict(A=pos),heading=dict(A=0),
                  roles=dict(A=dict(task='play',route=dict(direction='前',climb=False))))
        sent=dict(step,inputs=dict(A=1))
        for inputs in (None,1,{},dict(B=1),dict(A=0,B=1),dict(A=True),
                       dict(A='RuntimeError'),dict(A=-1)):
            with self.subTest(inputs=inputs):
                skipped=step if inputs is None else dict(step,inputs=inputs)
                self.assertFalse(mc.blocked_directions([skipped,skipped],'A',state))
                self.assertFalse(mc.blocked_directions([sent,skipped],'A',state))
        self.assertEqual(mc.blocked_directions([sent,sent],'A',state),{'前'})


class ExplorationMemoryTests(unittest.TestCase):
    def test_short_unvisited_turn_beats_repeated_corridor(self):
        state = dict(corridor(),pos=dict(x=5.2,y=64,z=4.5))
        for y in (-1,0,1):
            state['blocks'].append(dict(x=1,y=y,z=0,name='stone' if y==-1 else 'air'))
        trail = [dict(A=dict(x=5,z=z)) for z in (3,4,5)]
        options = mc.explore_routes(state,'A',trail,[],mc.routes_for(state))
        self.assertEqual(list(options),['右方连续1格空地'])
        for slot, blocked in [('B',[]),('A',['右'])]:
            normal = mc.routes_for(state)
            self.assertEqual(mc.explore_routes(state,slot,trail,blocked,normal),normal)

    def test_desktop_only_publishes_enabled_first_person_view(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder, patch('team_mc.Path.home',return_value=Path(folder)):
            root=Path(folder)/'.dsh/team-game/mc-view'
            src=Path(folder)/'image'
            src.write_bytes(b'frame')
            view=dict(mode='offscreen',path=str(src),state=dict(pos=dict(x=1,y=2,z=3)))
            mc.publish_view('A',view)
            self.assertFalse(root.exists())
            root.mkdir(parents=True)
            mc.publish_view('A',dict(view,mode='schematic'))
            self.assertFalse((root/'A.png').exists())
            mc.publish_view('A',view)
            self.assertEqual((root/'A.png').read_bytes(),b'frame')
            self.assertIn('Y 2.0',(root/'A.txt').read_text())
            import json
            def snapshot():
                return json.loads((root/'A.json').read_text())
            self.assertIsNone(snapshot()['playerSlots'])
            slots=[None]*46
            slots[36]=dict(name='stone',count=12)
            slots[45]=dict(name='shield',count=1)
            view['state'].update(playerSlots=slots,hotbarStart=36,hotbarIndex=0,
                health=15.5,food=18,experience=dict(level=4,progress=.25),blocks=[{}])
            mc.publish_view('A',view)
            data=snapshot()
            self.assertEqual(data['playerSlots'],slots)
            self.assertEqual(data['hotbarIndex'],0)
            self.assertEqual(data['experience']['level'],4)
            self.assertNotIn('blocks',data)
            view['state']['playerSlots']=[None]*46
            mc.publish_view('A',view)
            self.assertFalse(any(snapshot()['playerSlots']))

    @patch('team_runtime.infer')
    def test_play_forbidden_key_stays_blocked(self,infer):
        infer.return_value=dict(action=dict(keys_33ms=[['F11']]))
        r=florr_actor.predict('A','frame',dict(task='play',text='攻击'),idle=True)
        self.assertIsNone(vision.packet(r['action']))
        infer.assert_called_once()
        self.assertEqual(infer.call_args.args[2],'攻击')
