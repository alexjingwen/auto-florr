import unittest
from episode62 import episodes, categories
def turn(i,**kw):
    s=dict(pos=dict(x=0,y=0,z=0),stock={},held='',gear={},life=0,wet=False,oxygen=None)
    s.update(kw)
    return dict(i=i,end=i*.5,inputs=1,after=s,kind='play')
class Check(unittest.TestCase):
    def test_observations(self):
        r=episodes([turn(1),turn(2),turn(3),turn(4,life=1),turn(5,life=1)])
        self.assertEqual([e['stationary']['seconds'] for e in r],[1,.5])
        for changed in (dict(pos=dict(x=.5,y=0,z=0)),dict(stock=dict(a=1)),dict(held='a'),dict(gear=dict(a=1)),dict(oxygen=1)):
            q=episodes([turn(1),turn(2),turn(3,**changed)])
            self.assertEqual(q[0]['stationary']['seconds'],.5)
        self.assertFalse(episodes([turn(1),turn(7)])[0]['stationary'])
    def test_unapplied(self):
        row=dict(turn(1),inputs='RuntimeError',urgent=True)
        r=episodes([row])[0]
        self.assertEqual((r['inputs'],r['input_errors'],r['urgent_zero']),(0,1,0))
    def test_receipts(self):
        r=episodes([turn(i) for i in range(1,7)])
        stream=[]
        for item in [dict(held=['a']),dict(applied=[1],released=['a']),dict(released=['b']),dict(idle=True),dict(ignored=['foo']),None]:
            if item is not None:stream.append((dict(event='receipt'),dict(result=item)))
            stream.append((dict(event='turn'),{}))
        counts=categories(stream,r)
        self.assertEqual(counts,dict(held=1,applied=1,release_only=1,idle=1,ignored_or_timeout=1,no_actor_receipt=1))
        self.assertEqual(r[0]['stationary']['receipts'],counts)
