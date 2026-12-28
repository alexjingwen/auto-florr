import json
from unittest import TestCase
from unittest.mock import patch
import game_context
import team_plan


class FeedbackTests(TestCase):
    @patch('game_knowledge.context',return_value={})
    @patch('team_plan.stalled_roles',return_value=[])
    @patch('team_plan.scene_facts',return_value={})
    @patch('team_plan.planner_image',return_value='frame')
    @patch('qwen_planner.send_plan')
    def test_receipt_is_not_an_outcome(self,send,*unused):
        context=game_context.GameContext('florr')
        observed={'B':dict(label='开始',insideBefore=False,insideAfter=True,clicked=False)}
        context.remember(dict(game='florr',menuFeedback=observed,inputs={'B':dict(dx=1,dy=2,keys=[])}))
        send.return_value=dict(roles={'B':dict(task='enter',text='点击开始',focus='panel')},
                               strategy='solo',guide=0,brief='B 在大厅')
        result=team_plan.live_decision({'B':'sample'}, {}, context.payload())
        messages=send.call_args.args[0]['messages']
        recent=json.loads(messages[1]['content'][0]['text'])['近期反馈']
        self.assertEqual(recent[-1]['上轮按钮反馈'],observed)
        self.assertIn('insideAfter',messages[0]['content'])
        self.assertEqual(result['roles']['B']['focus'],'panel')
