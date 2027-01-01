import unittest,policy56
class Net(unittest.TestCase):
 def test_swap(self):
  p=[['action',True,'',{'a':-5,'b':1},0],['action',True,'',{'b':-1,'a':5},0]]
  r=policy56.recent_effects(p)
  self.assertEqual(r['回执净变化'],{})
  self.assertEqual(r['先后增减抵消的件数'],{'a':5,'b':1})
  self.assertEqual(r['所测累计水平移动'],0)
 def test_partial(self):
  p=[['action',True,'',{'a':-5},.7],['action',True,'',{'a':3,'b':-1},None]]
  r=policy56.recent_effects(p)
  self.assertEqual(r['回执净变化'],{'a':-2,'b':-1})
  self.assertEqual(r['测得水平移动步数'],1)
 def test_sparse(self):
  self.assertIsNone(policy56.recent_effects([{},[0,None,1,{},0],[1,2,3,{'item':-1},0]]))
 def test_scope(self):
  self.assertIsNone(policy56.recent_effects([[1,2,3,{'k':-2},0]]+[[1,2,3,{'k':2},0]]*4))
 def test_grouped(self):
  items=['独立行动','互动 增益 道具','移动 左','互动 消耗 道具','丢弃 余1 ×2','自由操作']
  grouped=policy56.grouped_menu(items)
  recovered=[k+(' '+q if q else '') for k,options in grouped.items() for q in options]
  self.assertCountEqual(recovered,items)
 def test_model_review(self):
  from unittest.mock import patch
  import json
  with patch.object(policy56,"post")as request:
   test={"连续实效":{"增减":1}}
   self.assertIsNone(policy56.reflect({},["移动"]))
   request.assert_not_called()
   def give(s):request.return_value=dict(choices=[dict(message=dict(content=json.dumps({"目标":"探索","瓶颈":"阻塞","建议类别":s})))])
   give("虚构"); self.assertIsNone(policy56.reflect(test,["移动 左"]))
   give("移动"); self.assertEqual(policy56.reflect(test,["移动 左","其他"])["建议类别"],"移动")
   request.side_effect=TimeoutError()
   self.assertIsNone(policy56.reflect(test,["移动 左"]))
 def test_complete(self):
  items=['独立行动','互动 增益 道具','移动 左','互动 消耗 道具','丢弃 余1 ×2','自由操作']
  self.assertEqual(items,policy56.complete_command('minecraft',{},items))
  def run(k):return policy56.complete_command('minecraft',{"阶段复核":{"建议类别":k}},items)
  self.assertCountEqual([c for k in policy56.grouped_menu(items)for c in run(k)],items)
  with self.assertRaises(ValueError):run('虚构')
 def test_no_roundtrip_review_across_unrelated_actions(self):
  self.assertIsNone(policy56.recent_effects([['操作 x',True,'',{'k':-1},0],['其他 x',True,'',{'k':1},0]]))
