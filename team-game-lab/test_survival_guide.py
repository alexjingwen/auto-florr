import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import mc_guide
import team_mc


class SurvivalGuideTests(unittest.TestCase):
    @patch('qwen_planner.search')
    @patch('qwen_planner.send_plan')
    def test_fixed_query_relevance_and_cache(self, plan, search):
        state=dict(inventory=[],gameMode='survival',trees=[dict(x=1843,z=2345)])
        plan.return_value={'topic':'wood','query':'private coordinates'}
        hit='https://minecraft.wiki Logs are part of a tree and make wood planks'
        search.return_value=['https://minecraft.net Welcome to Minecraft',
                             'https://minecraft.net.example.com wood tree logs',hit]
        with tempfile.TemporaryDirectory() as folder:
            first=mc_guide.survival_guide(state,cache_dir=Path(folder))
            second=mc_guide.survival_guide(state,cache_dir=Path(folder))
            self.assertEqual(first,second)
            self.assertEqual(first['hits'],[hit])
            self.assertNotIn('1843',str(plan.call_args))
            self.assertGreaterEqual(search.call_count,3)
            search.assert_any_call(mc_guide.TOPICS['wood'][0])
            plan.assert_called_once()

    @patch('qwen_planner.search',side_effect=TimeoutError)
    @patch('qwen_planner.send_plan',return_value={'topic':'craft'})
    def test_missing_materials_and_network(self, plan, search):
        with tempfile.TemporaryDirectory() as folder:
            result=mc_guide.survival_guide({},cache_dir=Path(folder))
            self.assertEqual(result['topic'],'surface')
            self.assertEqual(result['outcome'],'search_failed')
            self.assertIn('原木',result['summary'])

    @patch('team_mc.qwen.send_plan',return_value={'A':dict(task='wait',text='等待观察')})
    def test_actual_inventory_and_guide_reach_planner(self, send):
        state=dict(pos=dict(x=1.5,y=60,z=1.5),yaw=0,inventory=[['oak_log',2]],
                   trees=[dict(x=3,y=62,z=-1,name='birch_log')])
        guide=dict(reference='guide-url',summary='攻略示例',query='wood',hits=[],outcome='no_relevant_results')
        team_mc.plan({'A':dict(path=__file__,state=state)},[],guide=guide)
        text=send.call_args.args[0]['messages'][-1]['content'][1]['text']
        facts=json.loads(text.split(' ',1)[1])
        self.assertEqual(facts['inventory'],{'oak_log':2})
        self.assertEqual(facts['共用攻略']['summary'],'攻略示例')
        self.assertEqual(facts['附近树木'][0]['forward'],2)
        self.assertEqual(facts['附近树木'][0]['right'],2)

    def test_dynamic_actions_use_server_indices(self):
        state=dict(options=[dict(kind='unknown'),
                            dict(kind='craft',name='slime_block',count=1,cost=['slime_ball×9']),
                            dict(kind='gather',name='gravel',distance=2.1,visible=True)])
        actions=team_mc.interactions(state)
        self.assertEqual([r['index'] for r in actions.values()],[1,2])
        self.assertEqual(team_mc.interactions({}),{})
        for route in actions.values():
            self.assertFalse(team_mc.continue_walk(dict(task='play',route=route),1,None,state))

    @patch('team_mc.qwen.send_plan')
    def test_planner_can_select_non_wood_recipe(self, send):
        state=dict(inventory=[['clay_ball',4]],
                   options=[dict(kind='craft',name='clay',count=1,cost=['clay_ball×4'])])
        label=next(iter(team_mc.interactions(state)))
        send.return_value={'A':dict(task='play',text=label)}
        roles=team_mc.plan({'A':dict(path=__file__,state=state)},[])
        self.assertEqual(roles['A']['route'],dict(index=0,kind='craft',name='clay'))

    def test_delta_counts_split_stacks_and_consumption(self):
        self.assertEqual(team_mc.inventory_delta([['a',3],['b',1]],[['a',1],['a',2],['c',4]]),
                         {'b':-1,'c':4})
        self.assertIsNone(team_mc.inventory_delta(None, [['a',1]]))
        self.assertIsNone(team_mc.inventory_delta([['a',1]], None))

    def test_attempt_requires_matching_movement_or_dig_receipt(self):
        forward = dict(direction='前')
        gather = dict(kind='gather', name='oak_log')
        for action in (dict(look=[10,0]), dict(held=['left']), dict(held=['forward','back']),
                       dict(lb='swing'), dict(lb='press', block='dirt')):
            receipt = [dict(applied=[action])]
            self.assertFalse(team_mc.route_attempted(forward, receipt))
            self.assertFalse(team_mc.route_attempted(gather, receipt))
        self.assertFalse(team_mc.route_attempted(forward, []))
        self.assertTrue(team_mc.route_attempted(forward, [dict(applied=[dict(held=['jump','forward'])])]))

    def test_only_confirmed_digs_without_observed_gains_count(self):
        role = dict(task='play',route=dict(kind='gather',name='stone'))
        for attempted, delta in ((True, {'cobblestone':1}), (True, None), (False, {})):
            row = dict(roles=dict(A=role),results=dict(A=dict(attempted=attempted,delta=delta)))
            self.assertEqual(team_mc.unrewarded_materials([row],'A'), [])

    def test_gather_feedback_reaches_planner_and_expires_on_late_pickup(self):
        inventories = iter([[], [], [['oak_log',1]], [['oak_log',1]]])
        def capture(path):
            path.write_bytes(b'view')
            option = dict(kind='gather',name='oak_log',distance=2,visible=True)
            return dict(path=str(path),state=dict(inventory=next(inventories),options=[option]))
        def choose(game, frames, facts, history, purpose, *, destinations):
            return dict(A=dict(task='play',text=destinations['A'][0]))
        with patch('team_runtime.session'), patch('team_runtime.check_memory'), \
                patch('mc_controller.start') as start, patch('mc_guide.guide_snapshot',return_value=None), \
                patch('team_vision.assignments',side_effect=choose) as plan, \
                patch('team_vision.predict',return_value=dict(action=dict(keys_33ms=[['LB']]*6))), \
                patch('team_vision.log'), patch('team_vision.review_sample'), \
                patch('team_mc.visited',return_value=[]), patch('game_context.previous',return_value=[]):
            bot = start.return_value
            bot.render_view.side_effect = capture
            bot.apply.side_effect = [[dict(applied=[dict(lb='press', block='oak_log')])], [], []]
            team_mc.run(1, 3, 25565)
        self.assertEqual(bot.apply.call_args_list[0].kwargs['gather'],
                         dict(kind='gather', index=0, name='oak_log'))
        facts = [c.args[2]['A'] for c in plan.call_args_list]
        self.assertEqual([f['近期没有背包收益的材料'] for f in facts], [[], ['oak_log'], []])
        history = plan.call_args.args[3]
        self.assertEqual(history[0]['results']['A'], dict(attempted=True, delta={}))
        self.assertEqual(history[1]['results']['A'], dict(attempted=False, delta={'oak_log':1}))

    @patch('team_mc.qwen.send_plan')
    def test_free_action_is_forwarded(self, send):
        send.side_effect=[{'A':dict(task='play',text=text)} for text in ('自由操作','转身查看身后生物')]
        roles=team_mc.plan({'A':dict(path=__file__,state={})},[])
        self.assertEqual(roles['A'],dict(task='play',text='转身查看身后生物'))

    def test_background_search_has_one_request_and_isolates_keys(self):
        import threading
        import qwen_planner as q
        entered=threading.Event()
        release=threading.Event()
        calls=[]
        def fetch(topic):
            calls.append(topic)
            entered.set()
            release.wait(2)
            return topic
        reader=q.BackgroundGuide(fetch)
        self.assertIsNone(reader.read('one','wood'))
        self.assertIsNone(reader.read('one','wood'))
        self.assertTrue(entered.wait(1))
        self.assertEqual(len(calls),1)
        release.set()
        reader.worker.join(2)
        self.assertEqual(reader.read('one','wood'),'wood')
        self.assertIsNone(reader.read('two','tools'))
        reader.worker.join(2)
        self.assertEqual(reader.read('two','tools'),'tools')

    @patch('qwen_planner.search')
    def test_search_diversity_partial_timeout(self, search):
        import qwen_planner as q
        def fetch(query):
            if query=='bad': raise TimeoutError()
            return [query,'duplicate']
        search.side_effect=fetch
        self.assertEqual(q.search_many(['a','bad','b','b']),['a','b','duplicate'])

    def test_combined_inputs_and_wheel(self):
        from team_web import command
        action=dict(mouse=dict(wheel=-1),keys_33ms=[['shift','e','RB'],['MB','two']])
        result=command('runner',dict(action=action))
        self.assertEqual(result['keys'],[['Shift','e','RB'],['MB','2']])
        self.assertEqual(result['wheel'],-1)
        self.assertEqual(command('dock',dict(action=dict(mouse=dict(wheel=1))))['wheel'],1)

    def test_owned_station_is_visible_without_hiding_choices(self):
        state=dict(inventory=[['crafting_table',1],['crafting_table',1]],
                   options=[dict(kind='craft',name='crafting_table',count=1,cost=['oak_planks×4']),
                            dict(kind='place',name='crafting_table')])
        choices=team_mc.interactions(state)
        self.assertEqual(len(choices),2)
        self.assertTrue(all('背包已有2' in label for label in choices))
