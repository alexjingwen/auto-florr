"""Use the real team loop with a local stand-in for the bridge and models."""
import os
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

import game_context
import team_mc as mc


class GatherFeedback(unittest.TestCase):
    def round_trip(self, receipt, before, after, *, task='play', kind='gather'):
        bot = Mock()
        inventories = iter((before, after))
        def render(path):
            path.write_bytes(b'frame')
            state = dict(pos=dict(x=0,y=64,z=0), yaw=0)
            items = next(inventories)
            if items is not None:
                state['inventory'] = items
            return dict(path=str(path),state=state)
        bot.render_view.side_effect = render
        bot.apply.return_value = [receipt]
        role = dict(task=task,text='原木',route=dict(name='oak_log',kind=kind))
        with patch('team_runtime.session', return_value=nullcontext({})), \
                patch('team_runtime.check_memory'), patch('mc_controller.start',return_value=bot), \
                patch('mc_guide.guide_snapshot', return_value=None), patch('team_mc.publish_view'), \
                patch('team_mc.visited', return_value=[]), patch('team_vision.log') as log, \
                patch('team_vision.predict',return_value=dict(action=dict(keys_33ms=[['LB']]))), \
                patch('team_mc.plan',return_value=dict(A=role)), patch.dict(os.environ,{game_context.ENV:'{}'}):
            result = mc.run(1,1,12345)
            self.event = log.call_args.args[0]
        context = game_context.GameContext('minecraft')
        context.remember(result)
        self.saved, = context.rounds
        with patch('team_vision.assignments',return_value={}) as planner:
            mc.plan({'A':dict(path=__file__,state={})}, context.rounds)
        return planner.call_args.args[2]['A']['近期没有背包收益的材料']

    press = dict(applied=[dict(lb='press',block='oak_log')])

    def test_confirmed_dig_without_inventory_gain_reaches_next_round(self):
        for before, after in [([],[]),([['stone',4]],[['stone',1],['stone',3]])]:
            self.assertEqual(self.round_trip(self.press, before, after), ['oak_log'])
            self.assertNotIn('inventory', self.saved)
            self.assertNotIn('stone', str(self.saved))

    def test_absence_is_not_a_gain_or_a_failure(self):
        for before,after in [(None,[['oak_log',2]]),([['oak_log',2]],None)]:
            self.assertEqual(self.round_trip(self.press,before,after), [])
            self.assertNotIn('A', self.event['results'])

    def test_only_a_matching_dig_counts(self):
        for item in [dict(look=[2,2]),dict(slot='one'),dict(lb='attack'),dict(lb='swing'),
                     dict(lb='press',block='birch_log')]:
            self.assertEqual(self.round_trip(dict(applied=[item]),[],[]), [])
        self.assertEqual(self.round_trip(dict(self.press,ok=False),[],[]), [])
        self.assertEqual(self.round_trip(self.press,[],[],task='wait'), [])
        self.assertEqual(self.round_trip(self.press,[],[],kind='equip'), [])
        self.assertEqual(self.round_trip(self.press,[],[['oak_log',1]]), [])
