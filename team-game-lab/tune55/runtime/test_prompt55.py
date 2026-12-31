"""Model input and passive telemetry checks. No external API or game needed."""
import copy
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import strategy55 as s
import team_mc
import team_vision


class Evidence55(unittest.TestCase):
    def setUp(self):
        self.target = dict(kind='gather', name='birch_log', visible=False,
            distance=17, at=dict(x=37, y=100, z=-25), pathCheck=dict(status='found',steps=24))
        self.state = dict(options=[self.target], capacity=dict(free=0, room=dict(dirt=4)),
                          health=13, safety=dict(enemy='skeleton',enemyDirection='左后',enemyDistance=3))

    def test_external_objective(self):
        with patch.dict(os.environ, {'AUTOPLAY_MC_MISSION':'  探索高地 '}):
            self.assertEqual(s.objective(),'探索高地')
        with patch.dict(os.environ, {}), tempfile.TemporaryDirectory() as d, patch.object(Path,'home',return_value=Path(d)):
            os.environ.pop('AUTOPLAY_MC_MISSION',None)
            self.assertEqual(s.objective(),'')
            p=Path(d)/'.dsh/team-game/mc-mission.txt'
            p.parent.mkdir(parents=True)
            p.write_text('采集'*140, encoding='utf-8')
            self.assertEqual(len(s.objective()),240)
            os.environ['AUTOPLAY_MC_MISSION']=''
            self.assertEqual(s.objective(),'')

    def test_same_item_capacity(self):
        row, = s.offer_table(self.state)
        self.assertEqual(row['路径段数'],24)
        self.assertEqual(row['同名可续堆叠上限'],0)
        self.state['capacity']['room']['birch_log']=3
        self.assertEqual(s.offer_table(self.state)[0]['同名可续堆叠上限'],3)
        self.state['capacity']['free']=1
        self.assertEqual(s.offer_table(self.state)[0]['一种新掉落的空间'],'空位足够')

    def test_no_absolute_position_or_false_path(self):
        self.target['pathCheck']['status']='incomplete'
        row, = s.offer_table(self.state)
        self.assertNotIn('路径段数',row)
        self.assertNotIn('37',str(row))
        self.assertIn('未搜完',row['通路'])

    def test_private_identity(self):
        self.assertEqual(s.selected_offer(dict(route=dict(kind='gather',index=0)),self.state),
                         s.offer_snapshot(self.state)[0])
        for route in [dict(kind='gather', index=i) for i in (-1,1,False)]+[dict(kind='eat',index=0)]:
            self.assertIsNone(s.selected_offer(dict(route=route),self.state))

    def test_stack_order_no_policy(self):
        state=dict(inventory=[['sand',4],['sand',1],['torch',1],['stick',1]],
                   options=[dict(kind='place',name=n) for n in ('torch','sand')])
        old=copy.deepcopy(state)
        self.assertEqual(s.stack_effects(state),{'sand':[4,0],'torch':[1,1]})
        self.assertEqual(state,old)

    def test_receipt_and_life_boundary(self):
        row=dict(results={'A':dict(delta={'sand':1})}, observedRisk={'A':dict(health=15)},
                 health={'A':13}, inventoryFree={'A':0},roles={'A':dict(text='采集')})
        rows=[row,dict(results={'A':dict(status='respawned')}),row]
        actual,=s.outcome_series(rows,'A')
        self.assertEqual((actual['生命变化'],actual['动作前空格']),(-2,0))
        self.assertEqual(actual['所得变化'],{'sand':1})

    def test_fresh_feedback_only(self):
        row=dict(packets={'A':dict(keys=[['s']]*6)},inputs={'A':1},
            start={'A':dict(x=37,z=-3)},end={'A':dict(x=37,z=-3)},
            observedRisk={'A':dict(health=15,safety=dict(enemyDistance=4))})
        text=s.actor_brief(self.state,[row],'A')
        for field in ['左后','0.0格','-1.0','-2.0']:
            self.assertIn(field,text)
        self.assertNotIn('37',text)
        for override in [dict(inputs={'A':0}),dict(results={'A':dict(status='respawned')})]:
            self.assertNotIn('刚才',s.actor_brief(self.state,[dict(row,**override)],'A'))

    def test_no_injected_packet(self):
        model=dict(action=None)
        with patch.object(team_vision,'infer_step',return_value=model) as infer:
            for role in (dict(urgent=True),dict(delegated=True,verify='拉开距离')):
                result=team_mc.predict_step('A',dict(state=self.state,path='frame.png'),role,[])
                self.assertIs(result,model)
                self.assertIn('左后',infer.call_args.args[2])
            self.assertIn('拉开距离',infer.call_args.args[2])

    def test_capacity_is_an_upper_bound(self):
        state=dict(capacity=dict(free=0,room={}),inventory=[['stone',64],['stone',3],['stick',2]])
        recipe=dict(name='tool',cost=['stone×3','stick×2'],count=1)
        self.assertEqual(s.craft_space_upper_bound(state,recipe),1)
        one=dict(name='slab',cost=['stone×2'],count=6)
        self.assertEqual(s.craft_space_upper_bound(state,one),-1)
        state['capacity']['room']['slab']=6
        self.assertEqual(s.craft_space_upper_bound(state,one),0)
        self.assertIsNone(s.craft_space_upper_bound(state,dict(one,cost=['missing×2'])))
        self.assertIsNone(s.craft_space_upper_bound(state,dict(one,cost=['slab×2'])))

    def test_phase_and_health(self):
        row=dict(observedRisk={'A':dict(health=15,safety=dict(enemyDistance=5))},
                 safety={'A':dict(enemyDistance=2)},health={'A':12},plannerSeconds=4)
        boundary=dict(results={'A':dict(status='respawned')})
        obs=s.pressure(dict(safety=dict(tick=12800)),[row,boundary,row],'A')
        self.assertEqual(obs['距夜间约秒'],10)
        self.assertTrue(obs['近期发生过重生'])
        self.assertIn([[5,2,3,4]],obs.values())
        self.assertEqual(s.pressure(dict(safety=dict(tick=23900)),[],'A')['距黎明约秒'],5)

    def test_alternatives_and_identity(self):
        self.state['pos']=dict(x=0,y=91,z=0)
        a=dict(self.target,at=dict(x=-24,y=92,z=17),variant='另一列')
        self.state['options'].append(a)
        options=team_mc.interactions(self.state)
        self.assertEqual([o['index'] for o in options.values()],[0,1])
        self.assertEqual([t['高差'] for t in s.offer_table(self.state)],[9,1])
        self.assertNotIn('-24',str(options))

    def test_scoped_history_and_receipt(self):
        import json
        r=dict(game='minecraft',scope='run',time=500,
               chosenResource={'A':self.target},
               pathChecks={'A':[{'对象':'birch_log','距离':17,'预检':'搜到抵达路线'}]},
               results={'A':dict(status=dict(kind='gather',name='birch_log',ok=True),
                                 delta={'birch_log':1})})
        missing=dict(r,results={'A':dict(status=dict(kind='gather',name='birch_log',ok=True),delta={})})
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/'actor-turns.previous').write_text(json.dumps(r)+'\n')
            items=[missing,dict(r,scope='other'),dict(r,game='other'),dict(r,time=1),dict(r,time=2200)]
            (root/'actor-turns.jsonl').write_text('\n'.join(map(json.dumps,items))+'\n{"broken"')
            events=s.recent_samples('run',['A'],root,now=1350)
            self.assertEqual(len(events),2)
            result=s.evidence_table(events,self.state,'A',now=1350)
            self.assertEqual(result,{'birch_log':{'搜到抵达路线':[1,2,17]}})
            self.assertFalse(s.evidence_table(events,self.state,'B',now=1350))
            self.assertFalse(s.evidence_table(events,self.state,'A',now=1800))
            self.assertIsNone(s.sample(dict(r,results={'A':dict(status='respawned')}),'A'))

    def test_actor_receives_all_projections(self):
        self.state['safety']['enemyRangeDelta']={'前':-1,'左':0.3,'后':1,'右':0.3}
        text=s.actor_brief(self.state,[],'A','绕到树后')
        for s1 in ('前-1.0','左+0.3','后+1.0','右+0.3','绕到树后'):
            self.assertIn(s1,text)

    def test_round_summary_is_not_an_action(self):
        for inputs in [0,1,18,None]:
            previous=[dict(inputs=inputs,results={},packets={'A':dict(keys=[['w']])})]
            text=s.actor_brief(self.state,previous,'A')
            self.assertNotIn('刚才',text)
            self.assertIn('左后',text)

    def test_only_the_commander_chooses_rechecks(self):
        for role in ({'verify':'6帧 远离'},dict(delegated=True,verify='敌距6格'),
                     dict(delegated=True,verify='短时机动'),dict(delegated=True,verify='0帧 停止')):
            self.assertIsNone(s.more_views(role,1,1,{},2,2))
        role=dict(delegated=True,verify='3帧 绕开障碍到空地')
        self.assertEqual(s.delegation(role),(3,'绕开障碍到空地'))
        self.assertTrue(s.more_views(role,1,0,{},2,2))
        self.assertTrue(s.more_views(role,2,1,{},2,2))
        self.assertFalse(s.more_views(role,3,1,{},2,2))
        self.assertFalse(s.more_views(role,1,1,{},2,3))
        self.assertFalse(s.more_views(role,1,1,dict(timedOut=True),2,2))
        self.assertFalse(s.more_views(role,1,'RuntimeError',{},2,2))

    def test_rechecks_are_new_model_calls(self):
        role=dict(delegated=True,verify='2帧 绕开障碍到空地')
        with patch.object(team_vision,'infer_step',side_effect=[dict(action=None),dict(action='second')]) as infer:
            result=[team_mc.predict_step('A',dict(state=self.state,path=file),role,[]) for file in ('a','b')]
        self.assertEqual([x['action'] for x in result],[None,'second'])
        self.assertEqual([x.args[1] for x in infer.call_args_list],['a','b'])
        for c in infer.call_args_list:
            self.assertIn('绕开障碍到空地',c.args[2])
            self.assertNotIn('2帧',c.args[2])

    def test_evidence_compression_preserves_choices(self):
        label='需接近目标（相对自身，距离单位格）'
        row={label:[dict(距离=i,搜索范围=dict(展开节点数=101)) for i in (3,15)],
             '可选目的地':['a','b'],'背包空格':0}
        saved=copy.deepcopy(row)
        small=s.concise_observation(row)
        self.assertEqual(row,saved)
        self.assertEqual(small['背包空格'],0)
        self.assertEqual(small['可选目的地'],['a','b'])
        self.assertEqual(small['一次联合路径搜索覆盖']['展开节点数'],101)
        self.assertEqual(small[label],[dict(距离=3),dict(距离=15)])

    def test_numeric_views(self):
        role=dict(delegated=True,verify='绕开障碍到空地',views=5)
        self.assertEqual(s.delegation(role),(5,'绕开障碍到空地'))
        for value in (0,-1,None,False,'5','N'):
            self.assertIsNone(s.delegation(dict(role,views=value)))
        self.assertIsNone(s.delegation(dict(role,delegated=False)))
        self.assertFalse(s.more_views(role,5,0,{},1,1))

    def test_numeric_views_on_maneuver_schema(self):
        import strategy54
        state=dict(gameMode='survival',health=20,知识库参考=dict(nodes=[
            dict(id='n',condition='condition',claim='claim',goal='goal')]))
        role=dict(text=strategy54.MANEUVER,node='none',evidence='路径受阻',
                  verify='绕过树干',fallback='检查地形',views=4)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,AUTOPLAY_QWEN='1'), \
                patch('qwen_planner.send_plan',return_value={'A':role}) as planner:
            f=Path(tmp)/'frame'
            f.touch()
            current=team_vision.assignments('minecraft',{'A':f},{'A':state},[],'test',
                      destinations={'A':[strategy54.MANEUVER]})['A']
            self.assertEqual(current['views'],4)
            definition=planner.call_args.args[0]['response_format']['json_schema']['schema']['properties']['A']
            self.assertEqual(definition['properties']['views']['type'],'integer')
            self.assertIn('views',definition['required'])

    def test_stack_horizon_changes_no_action(self):
        state=dict(capacity=dict(free=0),inventory=[['terracotta',2],['ladder',1]],
                   options=[dict(kind='place',name=n) for n in ('terracotta','ladder')])
        choices=team_mc.interactions(state)
        labels=list(choices)
        self.assertIn('本次后余1',labels[0])
        self.assertIn('累计成功放置2次',labels[0])
        self.assertIn('放置后余0，可空一格',labels[1])
        self.assertEqual(list(choices.values()),[dict(index=i,kind='place',name=o['name'])
                                               for i,o in enumerate(state['options'])])

    def test_storage_cost_visible_without_removing_choice(self):
        state=dict(gameMode='survival', health=20,food=20,inventory=[['birch_log',24]],
                   options=[], yaw=0,pos=dict(x=1,y=5,z=0))
        def choose(game,images,facts,*args,destinations,**kwargs):
            matches=[t for t in destinations['A'] if '制箱' in t]
            self.assertEqual(len(matches),1)
            self.assertIn('原木至多1根',matches[0])
            self.assertIn('木板和木棍',matches[0])
            return {'A':dict(task='play',text=matches[0])}
        with patch.object(team_vision,'assignments',side_effect=choose):
            role=team_mc.plan({'A':dict(path='unused',state=state)},previous=[],knowledge={})['A']
        self.assertEqual(role['route'],dict(kind='secure',name='chest'))

    def test_decision_is_not_post_action_frame(self):
        old={'enemy':None,'wet':False}
        new={'enemy':'zombie','enemyDistance':3,'wet':False}
        actual=dict(safety=dict(A=new),health=dict(A=19),roles={'A':{}},
                    observedRisk=dict(A=dict(safety=old,health=20)))
        saved=copy.deepcopy(actual)
        prior=s.decision_baseline(actual)
        self.assertEqual(actual,saved)
        self.assertEqual(prior['safety']['A'],old)
        self.assertEqual(prior['health']['A'],20)
        states={'A':dict(safety=new,health=19,gameMode='survival')}
        self.assertIsNone(team_mc.new_emergency(states,actual))
        self.assertTrue(team_mc.new_emergency(states,prior)['A']['urgent'])
        self.assertIsNone(team_mc.new_emergency(states,s.decision_baseline(dict(
            actual,observedRisk={'A':dict(safety=new,health=19)}))))

    def test_life_boundary_discards_only_expired_context(self):
        event=dict(health={'A':20,'B':17},safety={'A':{'enemy':'zombie'},'B':{}},
                   roles={'A':{'urgent':True},'B':{'task':'play'}},
                   results={'A':{'status':'respawned'}},observedRisk={'A':dict(health=1)})
        prior=s.decision_baseline(event)
        self.assertEqual(prior,dict(health={'B':17},safety={'B':{}},roles={'B':{'task':'play'}}))
        self.assertIsNone(team_mc.new_emergency({'A':dict(health=20,safety={})},prior))

    def test_grouped_observations(self):
        group=[dict(name='mob',range=i,bearing='前',y=3,x=70) for i in [3,0.5]]
        self.assertEqual(s.nearby_groups(dict(entities=group)),
                         [['mob','前',.5,3],['mob','前',3,3]])
        self.assertFalse(s.nearby_groups(dict(entities=[None,{}])))

    def test_projection_is_evidence_not_a_packet(self):
        self.state['safety']['enemyRangeDelta']={'前':-1,'左':0.3,'后':1,'右':0.3}
        with patch.object(team_vision,'infer_step',return_value=dict(action=None)) as infer:
            result=team_mc.predict_step('A',dict(state=self.state,path='now'),
                       dict(delegated=True,verify='绕开障碍',views=3),[])
            self.assertIsNone(result['action'])
            for word in ('前-1.0','左+0.3','后+1.0','右+0.3','绕开障碍'):
                self.assertIn(word,infer.call_args.args[2])
            self.assertIn('左后',infer.call_args.kwargs['retry_prompt'])
            self.assertNotIn('steering',infer.call_args.kwargs)
