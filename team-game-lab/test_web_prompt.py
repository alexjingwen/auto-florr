import json,unittest
from unittest.mock import patch
import qwen_planner as q

class LivePrompt(unittest.TestCase):
 def test_feedback(self):
    p=q.Planner(dict(name='test',id='ui'),dict(id='mlx:lumine2'),'goal','adaptive:web:a')
    p.control='click 112 351'
    p.task='select'
    p.evidence='next'
    p.progress=[dict(hud='before'),dict(hud='after')]
    prompt=q.web_prompt(p,dict(hud='after',targets=[['marker',418,104]],recent=[dict(idle=True)]),'route',{})
    for label in ['before','after','next','418,104','尚未尝试','阶段目标']:
        self.assertIn(label,prompt)
    self.assertNotIn('【制定路线】',prompt)
 def test_no_missing_control(self):
    with patch.object(q,'_request_json',side_effect=[dict(task='move'),dict(task='move',control='native')]) as ask:
        self.assertEqual(q.ask('网页规划。','frame')['control'],'native')
        self.assertEqual(ask.call_count,2)
 def test_wait_and_done_survive_control_normalization(self):
    for control in ("wait", "done"):
        with patch.object(q,'_request_json',return_value=dict(task='复核',control=' '+control+' ')):
            self.assertEqual(q.ask('网页规划。','frame')['control'],control)
 def test_excess_keys_replanned(self):
    with patch.object(q,'_request_json',side_effect=[dict(task='move',control='key a b c d e'),dict(task='move',control='native')]) as ask:
        self.assertEqual(q.ask('网页规划。','frame')['control'],'native')
        self.assertIn('native、wait或done',ask.call_args.args[0])
 def test_answers(self):
    self.assertEqual(q.task_text(dict(task='走到前方树旁',answer='无')),'走到前方树旁')
    self.assertEqual(q.task_text(dict(task='选第2行第1列',answer='安全：(2,1)。')),'安全：(2,1)。下一步，选第2行第1列')
 def test_grid_in_prompt(self):
    p=q.Planner(dict(name='test',id='ui'),dict(id='mlx:lumine2'),'goal','adaptive:web:a')
    prompt=q.web_prompt(p,dict(grids=[dict(xs=[111,222],ys=[100,200],rows=[['A',1],['B','A']])]),'',{})
    self.assertIn('111,222',prompt)
    self.assertIn('没有固定含义',prompt)
 def test_malformed_action_replanned(self):
    with patch.object(q,'_request_json',side_effect=[dict(task='move',control='ArrowRight Space'),dict(task='move',control='native')]) as ask:
        self.assertEqual(q.ask('网页规划。','frame')['control'],'native')
        self.assertEqual(ask.call_count,2)
 def test_shared_style(self):
    for name in ('扫雷','Minecraft','木头','灭灯','飞船','2048','俄罗斯方块'):
        self.assertNotIn(name,q.TASK_STYLE)
 def test_grid_coordinates(self):
    obs={'grids':[dict(xs=[100,250],ys=[400,515])]}
    self.assertEqual(q.resolve_control('cell 1 2',obs),'click 250 400')
    self.assertEqual(q.resolve_control('cell 2 1',obs),'click 100 515')
    self.assertEqual(q.resolve_control('key Space',obs),'key Space')
    for c in ('cell 0 1','cell 2 3','cell 3 1','cell 1 1 2'):
        with self.assertRaises(ValueError):q.resolve_control(c,obs)
    with self.assertRaises(ValueError):q.resolve_control('cell 1 1',{})
