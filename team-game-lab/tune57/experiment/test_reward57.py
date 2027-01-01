from reward57 import *
import unittest
def obs(items=None,gear=None,logs=0):
 return dict(hp=20,caps=metrics(items or {},gear or {}),wood=logs,distance=None)
def row(a,b,**kw):
 x=dict(start=a,end=b,deaths=0,gain=b['wood']-a['wood'],kind='other',clear=False,ok=True,stagnant=False)
 x.update(kw)
 return x
def group(*rows):
 return dict(parts=list(rows),deaths=sum(x['deaths']for x in rows))
class Reward(unittest.TestCase):
 def test_downgrade(self):
  a=obs({'stone_sword':1})
  b=obs({'stone_sword':1,'wooden_sword':1})
  self.assertLess(score(row(a,b,item='wooden_sword',kind='craft',product_gain=1)),0)
  self.assertEqual(score(row(a,b)),0)
 def test_tier(self):
  a=obs({'wooden_pickaxe':1});b=obs({'stone_pickaxe':1});c=obs({'iron_pickaxe':1})
  self.assertGreater(score(row(a,b)),0)
  self.assertGreater(score(row(a,c)),score(row(a,b)))
  self.assertEqual(score(row(b,obs({'stone_pickaxe':4}))),0)
 def test_refine(self):
  self.assertGreater(score(row(obs({'raw_iron':1}),obs({'iron_ingot':1}))),0)
  self.assertGreater(score(row(obs({'iron_ingot':8}),obs({'iron_chestplate':1}))),0)
  self.assertGreater(score(row(obs({'stone_pickaxe':1,'iron_ingot':3}),obs({'iron_pickaxe':1}))),0)
 def test_wear(self):
  a=obs({'iron_chestplate':1});b=obs({},dict(torso='iron_chestplate'))
  self.assertGreater(score(row(a,b)),0)
  self.assertEqual(score(group(row(a,b),row(b,a))),0)
 def test_death(self):
  self.assertLess(score(row(obs(),obs({'iron_chestplate':1,'iron_pickaxe':1},logs=3),deaths=1)),0)
 def test_distance(self):
  a=obs();b=obs(logs=1)
  fail=row(a,a,target='a',matched=0,far=True,ok=False)
  follow=row(a,b,target='a',matched=1,far=False)
  unrelated=row(a,b,target='x',matched=1,far=False)
  direct=row(a,b,target='a',matched=1,far=True)
  self.assertGreater(score(direct),score(group(fail,follow)))
  self.assertGreater(score(group(fail,follow)),score(group(fail,unrelated)))
  self.assertEqual(score(fail),0)
  self.assertEqual(score(row(a,b,target='a',matched=0,far=True)),score(unrelated))
 def test_waste(self):
  a=obs()
  self.assertLess(score(row(a,a,failed_effect=True)),0)
  wait=row(a,a,kind='wait',unchanged=True)
  self.assertEqual(score(wait),0)
  self.assertLess(score(group(wait,wait)),0)
 def test_wood(self):
  x=obs(logs=1); y=obs()
  self.assertLess(score(row(x,y,kind='craft',product_gain=1)),0)
  self.assertLess(score(row(x,y,kind='craft',product_gain=0)),score(row(x,y,kind='craft',product_gain=1)))

class Packing(unittest.TestCase):
 def test_dont_pay_for_slots(self):
  import logistics57 as v
  a=dict(obs(),free=0);b=dict(obs(),free=1)
  self.assertEqual(v.score(row(a,b,kind='discard')),0)
  self.assertLess(v.score(row(a,a,kind='discard',unchanged=True)),0)
  self.assertEqual(v.score(row(a,a,kind='discard',unchanged=True,urgent=True)),0)
  self.assertEqual(v.score(row(a,a,kind='discard',unchanged=True),0),0)
 def test_lookahead(self):
  import logistics57 as v
  a=dict(obs(),free=0);b=dict(obs(),free=1);c=dict(obs(),free=2)
  self.assertLess(v.score(group(row(a,b,kind='discard'),row(b,c,kind='discard'))),0)
  self.assertEqual(v.score(group(row(a,b,kind='discard'),row(b,c,kind='discard'),row(c,a))),0)
  self.assertEqual(v.score(group(row(a,a,kind='discard',unchanged=True),row(b,c))),0)
 def test_unchanged_control(self):
  import logistics57 as v
  a=dict(obs(),free=0)
  self.assertEqual(v.score(row(a,a,kind='discard',unchanged=True,failed_effect=True)),
                   score(row(a,a,kind='discard',unchanged=True,failed_effect=True)))
