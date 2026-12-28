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
        reminder=messages[1]['content'][-1]['text']
        self.assertIn('"上轮指针":"内"',reminder)
        self.assertIn('text 只写动词与按钮原文',reminder)
        self.assertEqual(recent[-1]['上轮按钮反馈'],observed)
        self.assertIn('insideAfter',messages[0]['content'])
        self.assertEqual(result['roles']['B']['focus'],'panel')
        for view in ('button_view','model_pointer'):
            context.remember(dict(game='florr',menuFeedback={'B':dict(observed['B'],view=view)},
                                  inputs={'B':'模型未输出输入'}))
            team_plan.live_decision({'B':'sample'}, {}, context.payload())
            reminder=send.call_args.args[0]['messages'][1]['content'][-1]['text']
            self.assertIn('菜单用 wide',reminder)
            self.assertNotIn('panel',reminder)

    def test_scoped_menu_observations(self):
        info=dict(label='继续',insideBefore=False,insideAfter=True,view='button_view')
        row=dict(menuFeedback={'B':info},inputs={'B':'模型未输出输入'})
        history=[dict(menuFeedback={'B':dict(info,label='开始')},inputs=row['inputs']),row,row]
        self.assertEqual(team_plan.menu_summary(history,'A'),{})
        self.assertEqual(team_plan.menu_summary(history,'B'),
                         dict(控件='继续',上轮指针='内',实际视野='局部',连续无输入=2,点击待核实=False))
        self.assertEqual(team_plan.menu_summary(history+[{}],'B'),{})
        click=dict(menuFeedback={'B':dict(info,clicked=True)})
        observed=team_plan.menu_summary(history+[click],'B')
        self.assertTrue(observed['点击待核实'])
        self.assertEqual(observed['连续无输入'],0)
