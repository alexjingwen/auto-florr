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
    def test_recovery_handoff(self):
        prev={'observedRisk':{'A':wet(13)}}
        role={'A':{'urgent':True}}
        def check(state):
            return mc.recovery_handoff({'A':state},role,prev)
        self.assertTrue(check(wet(16)))
        for state in (dict(wet(17),life=3),dict(wet(15),health=0),dict(wet(16),activeWindow='chest'),dict(wet(16),safety={'wet':False}),wet(None)):
            self.assertFalse(check(state))
        self.assertFalse(mc.recovery_handoff({'A':wet(16)},{'A':{'delegated':True}},prev))
    def test_tool_estimates_keep_choices(self):
        import policy56
        costs=[['tool',0.6]]
        opt=dict(kind='clear',name='block',seconds=7.5,toolSeconds=costs)
        self.assertEqual(policy56.dig_costs(dict(options=[opt,opt])),[['block',7.5,costs]])
        self.assertEqual(policy56.dig_costs(dict(options=[dict(opt,kind='wear')])),[])
    def test_single_flight_planner(self):
        import threading
        from types import SimpleNamespace
        record=SimpleNamespace(background=[])
        release=threading.Event()
        calls=[]
        def slow():
            calls.append('old')
            release.wait(3)
            return {'A':{'task':'obsolete'}}
        def new():
            calls.append('new')
            return {'A':{'task':'current'}}
        with patch('joy_trace.current',return_value=record),patch('joy_trace.event'),patch.object(mc,'risk_check',return_value={'A':wet(0)}) as risk:
            try:
                self.assertTrue(mc.responsive_plan(slow,{}, {})['A']['urgent'])
                self.assertTrue(mc.responsive_plan(new,{}, {})['A']['urgent'])
                self.assertEqual(calls,['old'])
                self.assertEqual(len(record.background),1)
                release.set()
                risk.return_value={'A':wet(20)}
                self.assertEqual(mc.responsive_plan(new,{}, {})['A']['task'],'current')
                self.assertEqual(calls,['old','new'])
            finally:release.set()
    def test_still_same_emergency(self):
        self.assertTrue(mc.same_hazard(wet(10),wet(9)))
        self.assertTrue(mc.same_hazard(wet(0),wet(-1)))
        for state in (dict(wet(7),life=3),dict(wet(10),health=19),dict(wet(10),activeWindow='chest'),dict(wet(10),safety={'wet':False}),wet(None),dict(wet(7),selected='changed')):
            self.assertFalse(mc.same_hazard(wet(7),state))
    def test_stage_objective_not_input(self):
        def objective(old,now):
            with patch('team_vision.infer_step',return_value=dict(action=None)) as model:
                reply=mc.predict_step('A',dict(path='test.png',state=wet(now)),dict(urgent=True,recovering=True),[dict(observedRisk={'A':wet(old)})])
                self.assertIsNone(reply['action'])
                return model.call_args.args[2]
        self.assertNotIn('岸边',objective(14,10))
        self.assertNotIn('岸边',objective(0,0))
        self.assertIn('岸边',objective(10,19))
