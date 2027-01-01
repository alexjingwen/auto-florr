import unittest,effects57
class WindowTests(unittest.TestCase):
 def setUp(self):
  self.w=effects57.Window()
  self.s={'life':1}
  self.e=dict(start={'A':{'x':-14,'z':37}},end={'A':{'x':-12,'z':37}},roles={'A':dict(delegated=True)},
      inputs={'A':1},results={'A':dict(status={'ok':False},delta={})})
 def test_reversal(self):
  self.w.see('A',self.s,self.e)
  self.w.see('A',self.s,dict(self.e,start=self.e['end'],end=self.e['start']))
  q=self.w.snapshot(self.s)
  self.assertEqual(q["首尾水平净位移"],0)
  self.assertEqual(q['各步水平位移总和'],4)
  self.assertEqual(q['动作帧数'],{'自主机动':2})
  self.assertNotIn('37',str(q))
 def test_scope_and_bound(self):
  for i in range(80):self.w.see('A',self.s,self.e)
  self.assertEqual(self.w.snapshot(self.s)['有输入步数'],40)
  self.assertFalse(self.w.snapshot(dict(life=2)))
  self.w.see('A',self.s,dict(self.e,results=dict(A={'status':'respawned'})))
  self.assertFalse(self.w.snapshot(self.s))
 def test_unknown(self):
  self.w.see('A',{},self.e);self.assertFalse(self.w.snapshot({}))
  self.w.see('B',self.s,self.e);self.assertFalse(self.w.snapshot(self.s))
