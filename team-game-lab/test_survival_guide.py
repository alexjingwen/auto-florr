import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import mc_guide
import team_mc


class SurvivalGuideTests(unittest.TestCase):
    @patch('qwen_planner.search', return_value=[])
    @patch('qwen_planner.send_plan', return_value={'topic':'craft'})
    def test_both_inventory_formats_allow_crafting_guide(self, plan, search):
        for inventory in ({'oak_log': 2}, [['oak_log', 2]]):
            with self.subTest(inventory=inventory), tempfile.TemporaryDirectory() as folder:
                guide = mc_guide.survival_guide(dict(inventory=inventory), cache_dir=Path(folder))
                self.assertTrue(guide['facts']['hasWood'])
                self.assertEqual(guide['topic'], 'craft')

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
            search.assert_called_once_with(mc_guide.TOPICS['wood'][0])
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
        self.assertEqual(facts['inventory'],state['inventory'])
        self.assertEqual(facts['共用攻略']['summary'],'攻略示例')
        self.assertEqual(facts['附近树木'][0]['forward'],2)
        self.assertEqual(facts['附近树木'][0]['right'],2)
