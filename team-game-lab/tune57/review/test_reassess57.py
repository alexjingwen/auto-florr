import unittest,policy56
from unittest.mock import patch
class Feedback(unittest.TestCase):
 def test_failed(self):
  r=['观测 道具',dict(ok=False),'',{},.3]
  self.assertIsNone(policy56.blocked_feedback([r]))
  a=policy56.blocked_feedback([r]*6)
  self.assertEqual(a['累计水平位移'],1.2)
  self.assertEqual(a['连续未成功且库存无变化'],4)
 def test_clear_on_unknown_and_progress(self):
  r=['采集 资源',False,'',{},0]
  for tail in ([],['等待',{},'',{},0],['尝试',True,'',{},None],['尝试',False,'',None,1],['采集',False,'',{'resource':1},1]):
   self.assertIsNone(policy56.blocked_feedback([r,r,tail]))
 def test_same_or_different(self):
  a=['探索 南',False,'',{},None]
  b=['使用 设施',{'ok':False},'',{},0]
  self.assertEqual(policy56.blocked_feedback([a,b])['已实际尝试'],{'探索':1,'使用':1})
 def test_review_owns_choice(self):
  obs={'连续实效':{'连续未成功且库存无变化':3}}
  offers=['尝试 原目标','尝试 相邻目标','探索']
  with patch.object(policy56,'post',return_value={'choices':[{'message':{'content':'{"目标":"接近","瓶颈":"阻塞","建议类别":"尝试"}'}}]}) as request:
   ans=policy56.reflect(obs,offers)
   self.assertEqual(ans['建议类别'],'尝试')
   self.assertNotIn("背包满只是症状",str(request.call_args))
   self.assertEqual(policy56.complete_command('minecraft',dict(obs,阶段复核=ans),offers),offers[:2])
