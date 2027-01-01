import unittest,team_mc as mc,policy56
from unittest.mock import patch,Mock
def state():
 return dict(inventory=[['a',64],['a',64],['b',1]],life=1,gameMode='survival',health=20,options=[
   dict(kind='discard',name='a',token='first',slot=9,count=64,amount=1),
   dict(kind='discard',name='a',token='first',slot=9,count=64,amount=64),
   dict(kind='discard',name='b',token='second',slot=10,count=1,amount=1)])
class Drop(unittest.TestCase):
 def test_labels(self):
  offers=mc.planning_offers(state())
  self.assertEqual(len(offers),3)
  labels=policy56.display(offers,'other')
  self.assertTrue('丢弃 重复占格 a×64 整组余64' in labels)
  self.assertTrue('丢弃 唯一一组 b×1 整组余0' in labels)
  self.assertEqual(list(labels.values())[:3],list(offers))
 def test_stale(self):
  s=state()
  offers=mc.planning_offers(s)
  key=list(offers)[1]
  role=dict(text=key,route=offers[key],task='play')
  bot=Mock()
  with patch.object(mc.team_runtime,'check_memory'):
   fresh=state()
   fresh['options'][1]['token']='different'
   bot._request.return_value={'data':fresh}
   self.assertIsNone(mc.verified_interaction(bot,s,role))
   bot.perform.assert_not_called()
   fresh=state()
   fresh['options'].reverse()
   bot._request.return_value={'data':fresh}
   mc.verified_interaction(bot,s,role)
   bot.perform.assert_called_once_with(1)
 def test_malformed(self):
  for key,val in (('amount',False),('amount',3),('slot',None),('token',None),('name','none')):
   s=state();s['options'][1][key]=val
   self.assertEqual(len(mc.planning_offers(s)),2)
