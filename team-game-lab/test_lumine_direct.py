"""Tests for commander feedback and autonomous dispatch. No live game or network."""
import tempfile
import time
import unittest
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import Mock, patch

import florr_command as command
import lumine_direct as actor
import team_live


ORDER = dict(goal='收集花瓣', fact='附近有掉落', tip='绕开虫群', verify='背包增加', fallback='转向空地')


class CommanderTests(unittest.TestCase):
    def setUp(self):
        self.live = team_live.Live(Mock(), Mock(), None, 'AB')
        self.command = command.Commander(self.live, Mock())
        self.states = dict(A='playing', B='offline')
        self.command.observe(self.states)
        self.command.started = time.monotonic()
        self.command.snapshot = self.command.epochs.copy()
        self.command.pending = Future()
        self.command.next_request = float('inf')
        logger = patch('team_vision.log')
        logger.start()
        self.addCleanup(logger.stop)

    def complete(self):
        self.command.pending.set_result(dict(strategy='solo', guide=0, basis='分散',
                                             roles=dict.fromkeys('AB', ORDER)))
        self.command.update({}, self.states)

    def test_orders_and_local_priority(self):
        self.complete()
        goal = self.command.objective('A', '默认', [])
        for field in ('goal', 'fact', 'tip'):
            self.assertIn(ORDER[field], goal)
        self.live.stats['A']['_idle_count'] = 2
        self.assertIn(ORDER['fallback'], self.command.objective('A', '默认', []))
        emergency = self.command.objective('A', '默认', ['生命下降'])
        self.assertIn('生命下降', emergency)
        self.assertNotIn(ORDER['goal'], emergency)

    def test_stale_order_removed_even_after_return(self):
        self.command.observe(dict(A='playing', B='lobby'))
        self.complete()
        self.assertEqual(list(self.command.orders), ['A'])
        self.assertEqual(self.command.objective('B', '新画面', []), '新画面')

    def test_delayed_or_failed_command_does_not_stop_actor(self):
        self.command.update({}, self.states)
        self.assertFalse(self.command.pending.done())
        self.command.pending.set_exception(TimeoutError())
        self.command.update({}, self.states)
        self.assertEqual(self.command.error, 'TimeoutError')
        self.assertEqual(self.command.objective('A', '本机观察', []), '本机观察')

    @patch('florr_command.team_plan.planner_image', return_value='data:image/png;base64,abc')
    @patch('florr_command.facts', return_value={'tutorial': False})
    @patch('game_knowledge.context', return_value={'nodes': ['先恢复生命']})
    def test_feedback_and_guide(self, *mocks):
        body = command.request({'A': 'p'}, {'notes': ['避免包围']},
            dict(recent=[dict(inputs={'A': dict(sent=True, cursor=[333, 456], dx=12)})]))
        ctx = body['messages'][1]['content'][0]['text']
        self.assertIn('先恢复生命', ctx)
        self.assertIn('避免包围', ctx)
        self.assertIn('"moved": true', ctx)
        self.assertNotIn('cursor', ctx)
        self.assertNotIn('333', ctx)

    @patch('team_runtime.check_memory')
    @patch('team_runtime.infer')
    def test_no_external_action_selection(self, infer, memory):
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest('需要 OpenCV 模型环境')
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)/'game.png'
            cv2.imwrite(str(p), np.zeros((128, 256, 3), dtype=np.uint8))
            capture = Mock(return_value=({'B': str(p)}, self.states))
            self.live.pointers = {'B': [40, 35]}
            self.live.move.return_value = {'B': dict(sent=True, cursor=[60, 33])}
            infer.return_value = dict(action=dict(mouse=dict(dx=20, dy=-2), keys_33ms=[['LB']]),
                                      diagnostics=dict(reader='lumine2-menu40', selected='确定'))
            with patch('florr_actor.named_control', side_effect=AssertionError), \
                    patch('team_vision.verified_pointer_action', side_effect=AssertionError), \
                    patch('team_live.quick_menu', side_effect=AssertionError):
                actor.step(self.live, 'B', capture, self.live.move, self.command)
            self.assertTrue(infer.call_args.kwargs['direct'])
            self.assertNotIn('确定', infer.call_args.args[2])
            self.assertEqual(self.live.move.call_args.args[0]['B'],
                             dict(dx=20, dy=-2, keys=[['LB']], cursor=[40, 35], clickOnly=True))
            self.assertEqual(self.live.pointers['B'], [60, 33])
            self.assertTrue(self.command.pending.running() or not self.command.pending.done())
            self.live.move.reset_mock()
            changed = Mock(side_effect=[({'B': str(p)}, self.states), ({}, {'B': 'lobby'})])
            actor.step(self.live, 'B', changed, self.live.move, self.command)
            self.live.move.assert_not_called()

    @patch('team_runtime.check_memory')
    @patch('team_runtime.infer')
    def test_verification_stops_all_roles(self, infer, check):
        capture = Mock(return_value=({}, dict(A='afk', B='offline')))
        with self.assertRaises(team_live.ModalWait):
            actor.step(self.live, 'B', capture, self.live.move, self.command)
        infer.assert_not_called()
        self.live.move.assert_not_called()
