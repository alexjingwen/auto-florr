import joytwin,threading,unittest,time,cv2,numpy as np
def pic(v):return cv2.imencode('.png',np.full((80,90,3),v,np.uint8))[1].tobytes()
class Service:
    def __init__(self): self.hold=threading.Event();self.hold.set()
    def scene(self,im,*args):
        self.hold.wait(2)
        return np.asarray([1.,0.]) if im[0,0,0] else np.asarray([0.,1.])
    def close(self):pass
class Fresh(unittest.TestCase):
    def test_cache_and_current(self):
        s=Service();m=joytwin.Latest(s)
        self.addCleanup(m.close); self.addCleanup(s.hold.set)
        m.offer('A',(1,),pic(0))
        self.assertIsNone(m.evidence('A',(1,),pic(0),.5))
        m.offer('A',(1,),pic(1))
        self.assertEqual(m.evidence('A',(1,),pic(1),.5)['与前次画面余弦相似度'],0)
        m.offer('A',(1,),pic(1))
        self.assertEqual(m.evidence('A',(1,),pic(1))['与前次画面余弦相似度'],1)
        s.hold.clear()
        m.offer('A',(1,),pic(2))
        self.assertIsNone(m.evidence('A',(1,),pic(1)))
        start=time.monotonic()
        self.assertIsNone(m.evidence('A',(1,),pic(2),.025))
        self.assertLess(time.monotonic()-start,.15)
        m.offer('A',(2,),pic(2));s.hold.set()
        self.assertIsNone(m.evidence('A',(2,),pic(2),.5))
        self.assertIsNone(m.evidence('A',(1,),pic(2)))
