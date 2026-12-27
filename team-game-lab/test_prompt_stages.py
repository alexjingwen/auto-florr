import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import florr_actor
import game_knowledge as kb
import knowledge_prompts as prompts
import team_vision


class PromptStages(unittest.TestCase):
    def test_actor_receives_only_field_goal(self):
        role = dict(task='play', text='接近左侧孤立目标', node='f1',
                    guideNote='untrusted', verify='target changed', fallback='another goal')
        with patch.object(team_vision, 'infer_step') as infer:
            florr_actor.predict('A','view',role)
            self.assertEqual(infer.call_args.args[2],role['text'])

    def test_wait_keeps_evaluation_for_next_turn(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/'frame'
            f.touch()
            state=dict(gameMode='survival',health=20,知识库参考=dict(nodes=[
                dict(id='n',condition='cond',claim='claim',goal='goal')]))
            result=dict(A=dict(text='等待观察',node='none',evidence='blocked',
                               verify='threat gone',fallback='reassess'))
            with patch('qwen_planner.send_plan',return_value=result) as planner,patch.dict(os.environ,AUTOPLAY_QWEN='1'):
                role=team_vision.assignments('minecraft',{'A':f},{'A':state},[],'test',
                                             destinations={'A':['go']})['A']
            system=planner.call_args.args[0]['messages'][0]['content']
            self.assertIn(prompts.MC,system)
            self.assertNotIn(prompts.EDIT,system)
            self.assertEqual((role['task'],role['verify'],role['fallback']),('wait','threat gone','reassess'))

    def test_review_cannot_erase_documented_mechanic(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=kb.connect(Path(tmp)/'kb.sqlite3')
            self.addCleanup(db.close)
            node=dict(op='add',target='',condition='cond',goal='goal',claim='fact',exception='except',
                      verify='test',fallback='fallback',support='documented',evidence=['web'],related=[])
            with patch('qwen_planner.send_plan',return_value=dict(changes=[node])) as planner:
                kb.maintain(db,'test',dict(web=dict(kind='web',text='source')))
                system=planner.call_args.args[0]['messages'][0]['content']
                self.assertIn(prompts.EDIT,system)
                self.assertNotIn(prompts.PLAN,system)
            attempt=dict(node,op='retire',target='n1.0',evidence=['session'],support='observation')
            with patch('qwen_planner.send_plan',return_value=dict(assessment='sample',changes=[attempt])) as planner:
                with self.assertRaisesRegex(ValueError,'aggregate'):
                    kb.maintain(db,'test',dict(session=dict(kind='aggregate',groups=[])))
                self.assertIn(prompts.REVIEW,planner.call_args.args[0]['messages'][0]['content'])
            self.assertEqual(kb.history(db,'test')[0],1)

    def test_receipt_is_not_progress(self):
        s=dict(kind='gather',name='crystal',ok=True)
        for delta,expected in [(None,'missing_inventory'),({},'no_gain'),({'stone':1},'other_gain'),({'crystal':1},'same_item_gain')]:
            self.assertEqual(prompts.outcome(dict(status=s,delta=delta)),expected)
        self.assertEqual(prompts.outcome(dict(status=dict(s,ok=False,detail='No path to the goal!'))),'no_path')

    def test_inventory_backed_recipe(self):
        import team_mc
        o=dict(kind='craft',name='clay',count=1,cost=['clay_ball×2','clay_ball×2'])
        state=dict(options=[o],inventory=[['clay_ball',3]])
        self.assertFalse(team_mc.planning_offers(state))
        state['inventory'].append(['clay_ball',1])
        self.assertEqual(next(iter(team_mc.planning_offers(state).values()))['index'],0)
