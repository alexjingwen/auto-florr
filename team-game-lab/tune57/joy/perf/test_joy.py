import os,unittest
from unittest.mock import patch,Mock
from types import SimpleNamespace as Bag
import joy_worker as w
from joy_suffix import FinishUnique,execute
class TestFast(unittest.TestCase):
 def test_borrowed(self):
  self.assertTrue(w.matches(dict(pid=8,port=1),lambda port:8))
  self.assertFalse(w.matches(dict(pid=5,port=1),lambda port:8))
 def test_owned(self):
  child=Mock(pid=14)
  d=dict(pid=14,port=3,_identity="session",_child=child)
  child.poll.return_value=None
  with patch.object(w.http.client,'HTTPConnection') as conn:
   response=conn.return_value.getresponse.return_value
   response.status=200
   response.read.return_value=b'wrong'
   self.assertFalse(w.matches(d,None))
   response.read.return_value=b'session'
   self.assertTrue(w.matches(d,None))
   child.poll.side_effect=[None,1]
   self.assertFalse(w.matches(d,None))
   child.poll.side_effect=None
   child.poll.return_value=1
   self.assertFalse(w.matches(d,None))
 def test_defer(self):
  p=Bag(paths=[[1,2,3,7],[1,2,4,7],[1,0,9]],idle=[1,0,0],strength=2)
  def path(tokens):
   h=FinishUnique(p,['one','two','three'],lambda x:x==8,4)
   for x in tokens:
    if h(x):break
   return h.selected,h.saved
  self.assertEqual(path([1,2]),(None,0))
  self.assertEqual(path([1,0]),(None,0))
  self.assertEqual(path([1,8]),(None,0))
  self.assertEqual(path([1,5,4]),(None,0))
  self.assertEqual(path([1,2,4]),('two',1))
  p.strength=0
  self.assertEqual(path([1,2,4]),(None,0))
 def test_restore(self):
  model=Bag(config=Bag(eos_token_id=1))
  before=Mock()
  proc=Bag(tokenizer=Bag(stopping_criteria=before))
  with patch.dict(os.environ,AUTOPLAY_JOY_SUFFIX='1'),self.assertRaises(TimeoutError):
   execute(Mock(side_effect=TimeoutError),Bag(paths=[[1]]),['a'],model,proc,max_tokens=1)
  self.assertIs(proc.tokenizer.stopping_criteria,before)
