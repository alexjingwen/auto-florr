import unittest
from unittest.mock import Mock
import team_mc as mc
import mc_guide as guides

class Priorities(unittest.TestCase):
    def test_shelter(self):
        s=dict(gameMode='survival',health=9,inventory=[['oak_log',8]],safety=dict(night=True))
        self.assertTrue(mc.safety_hold(s))
        self.assertFalse(mc.safety_hold(dict(s,safety={})))
        self.assertFalse(mc.safety_hold(dict(s,inventory=[])))
        self.assertEqual(mc.supply_value(s),32)
        self.assertTrue(mc.safety_hold(dict(s,health=6,safety=dict(enemy='skeleton'))))
    def test_guide(self):
        reader=Mock()
        s=dict(health=12,inventory=[['stone_pickaxe',1]])
        self.assertEqual(guides.guide_snapshot(reader,s)['topic'],'food')
        self.assertEqual(guides.guide_snapshot(reader,dict(s,health=20))['topic'],'progress')
        self.assertEqual(guides.guide_snapshot(reader,dict(s,safety=dict(escaping=True)))['topic'],'shelter')
        reader.read.assert_not_called()
    def test_filter(self):
        s=dict(gameMode='survival',food=14,inventory=[['apple',1]],options=[
            dict(kind='gather',name='chest',distance=2,visible=True),
            dict(kind='gather',name='oak_log',distance=1,visible=True,unsafe=True),
            dict(kind='eat',name='apple')])
        self.assertEqual(len(mc.planning_offers(s)),1)
        self.assertEqual(next(iter(mc.planning_offers(s).values()))['index'],2)

class Field(unittest.TestCase):
    @unittest.mock.patch('florr_status.classify',side_effect=lambda p:p)
    @unittest.mock.patch('florr_status.publish')
    @unittest.mock.patch('florr_status.time.sleep')
    @unittest.mock.patch('florr_status.approve',return_value=True)
    def test_reentry_after_interrupted_defeat(self,*mocks):
        import florr_status as f
        m=f.Monitor(Mock(side_effect=[{'A':v} for v in ('lost','lost','lobby','lobby','playing')]),Mock())
        m.attempted.add('A')
        m.check()
        self.assertEqual(m.start.call_count,2)
        self.assertEqual(m.recovered,{'A'})

class Contact(unittest.TestCase):
    def test_read_only_and_modal(self):
        import team_live
        move=Mock()
        live=team_live.Live(Mock(),move,Mock(),'AB')
        live.avoid_contact({},dict(A='playing',B='playing'))
        live.running=lambda:True
        live.workers={'A':{},'B':{}}
        live.avoid_contact({},dict(A='afk',B='playing'))
        move.assert_not_called()

class Terrain(unittest.TestCase):
    def test_corner(self):
        import numpy as np
        from florr_actor import steering_choices
        frame=np.full((480,800,3),145,np.uint8)
        frame[:250,390:]=[75,150,60]
        choices=steering_choices(frame,'travel')
        self.assertTrue(all(x>0 and y<0 for x,y in choices))
class StaleGather(unittest.TestCase):
    def test_abort(self):
        from unittest.mock import patch
        bot=Mock()
        target=dict(kind='gather',name='oak_log',at=dict(x=1,y=5,z=9),distance=3,visible=True)
        s=dict(gameMode='survival',health=20,life=1,inventory=[],options=[target])
        role=mc.nearby_log(s,[])
        with patch.object(mc.team_runtime,'check_memory'):
            for fresh in (dict(s,safety=dict(enemy='skeleton')),dict(s,options=[dict(target,unsafe=True)]),
                          dict(s,safety=dict(night=True),options=[dict(target,visible=False)])):
                bot._request.return_value={'data':fresh}
                self.assertIsNone(mc.verified_interaction(bot,s,role))
            bot.perform.assert_not_called()
            bot._request.return_value={'data':s}
            mc.verified_interaction(bot,s,role)
            bot.perform.assert_called_once_with(0)
