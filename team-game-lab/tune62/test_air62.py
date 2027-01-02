import unittest
from unittest.mock import patch
from test_mc_joy import wet
import team_mc as mc
class Air(unittest.TestCase):
    def test_real_poll_pattern(self):
        prior={'_air':mc.AirHistory(),'safety':{'A':{'wet':False}}}
        self.assertFalse(mc.new_emergency({'A':wet(None)},prior))
        self.assertFalse(mc.new_emergency({'A':wet(20)},prior))
        self.assertTrue(mc.new_emergency({'A':wet(19)},prior)['A']['urgent'])
        self.assertTrue(mc.emergency_roles({'A':wet(19)},prior))
        self.assertTrue(mc.new_emergency({'A':wet(19)},prior))
        self.assertFalse(mc.new_emergency({'A':wet(20)},prior))
        self.assertFalse(mc.new_emergency({'A':wet(20)},prior))
        self.assertTrue(mc.new_emergency({'A':wet(17)},prior))
        self.assertFalse(mc.new_emergency({'A':dict(wet(15),life=3)},prior))
        self.assertNotIn('oxygen',prior['safety']['A'])
    def test_unknown_dry_and_slots(self):
        prior={'_air':mc.AirHistory()}
        self.assertFalse(mc.new_emergency({'A':wet(20)},prior))
        self.assertFalse(mc.new_emergency({'B':wet(14)},prior))
        self.assertFalse(mc.new_emergency({'A':wet(None)},prior))
        self.assertFalse(mc.new_emergency({'A':wet(14)},prior))
        self.assertTrue(mc.new_emergency({'A':wet(12)},prior))
        self.assertFalse(mc.new_emergency({'A':dict(wet(10),safety={'wet':False,'oxygen':0})},prior))
        self.assertFalse(mc.new_emergency({'A':wet(9)},prior))
    def test_controls_do_not_set_action(self):
        result={'action':None}
        with patch('team_vision.infer_step',return_value=result) as infer:
            self.assertIs(result,mc.predict_step('A',dict(path='test.png',state=wet(9)),dict(urgent=True),[]))
            prompt=infer.call_args.args[2]
            for name in ('W','A','S','D','Shift','Space','鼠标','氧气读数 9'):self.assertIn(name,prompt)
            self.assertNotIn('按住',prompt)
