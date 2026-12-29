"""Regression cases for post-click samples. All input and workers are mocked."""
import json
from pathlib import Path
import sys
import tempfile
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch

import florr_actor
import team_vision


class AckProgressTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch('pathlib.Path.home', return_value=self.root))
        self.enterContext(patch('shutil.disk_usage', return_value=Mock(free=100*2**30)))
        enabled = self.root/'.dsh/team-game/training/buttons226/enabled'
        enabled.parent.mkdir(parents=True)
        enabled.touch()
        self.feedback = dict(insideBefore=True, insideAfter=True, clicked=True, label='确定')
        self.receipt = dict(cursor=[40, 35], dx=0, dy=0, keys=[['LB'], []])
        self.response = dict(actor_prompt='确定', diagnostics=dict(buttonHead=226),
                             action=dict(mouse=dict(dx=0, dy=0), keys_33ms=[['LB'], []]))

    def test_ack_requires_dispatched_left_click_inside_and_new_state(self):
        check = florr_actor.menu_evidence
        for state in ('lobby', 'playing'):
            evidence = check('ack', self.feedback, state, self.receipt)
            self.assertEqual((evidence['kind'], evidence['state']), ('transition', state))
            for bad in (None, {}, dict(sent=False, keys=[['LB']]), dict(keys=[['RB']]),
                        dict(keys=['LB']), dict(keys=[[], []])):
                self.assertIsNone(check('ack', self.feedback, state, bad))
            for flag in ('insideAfter', 'clicked'):
                self.assertIsNone(check('ack', dict(self.feedback, **{flag: False}), state, self.receipt))
        for state in ('offline', 'lost', 'unknown', 'afk', None):
            self.assertIsNone(check('ack', self.feedback, state, self.receipt))

    def test_structured_click_retains_source_without_token_reconstruction(self):
        path = self.root/'after.png'
        path.write_bytes(b'after')
        evidence = florr_actor.menu_evidence('ack', self.feedback, 'playing', self.receipt)
        def record(response, receipt):
            team_vision.review_sample('florr', 'A', dict(task='ack'), response,
                                      b'before', path, receipt, root=self.root, evidence=evidence)
        record(dict(self.response, diagnostics={}), self.receipt)
        record(self.response, dict(self.receipt, dx=9))
        record(self.response, dict(self.receipt, sent=False))
        self.assertEqual(list(self.root.glob('*/sample.json')), [])
        for reader in ('head226', 'link29', 'glyph30'):
            diag = dict(buttonHead=226)
            if reader != 'head226':
                diag['reader'] = reader
            for _ in range(2):
                record(dict(self.response, diagnostics=diag), self.receipt)
        rows = [json.loads(p.read_text()) for p in self.root.glob('*/sample.json')]
        self.assertCountEqual([row['reader'] for row in rows], ['head226', 'link29', 'glyph30'])
        for row in rows:
            self.assertEqual(row['actor'], 'Button226')
            self.assertFalse(row['rawAvailable'])
            self.assertFalse(row['raw'])
            self.assertEqual(row['receipt'], self.receipt)
            self.assertEqual(row['action'], team_vision.packet(self.response['action']))
            self.assertEqual(row['reason'], 'observed_progress')
            self.assertFalse(row['eligible_for_imitation'])
            self.assertEqual(row['status'], 'needs_review')

    def test_native_ack_has_isolated_count_and_size_limits(self):
        folder = self.root/'.dsh/team-game/training/actor-reconnect'
        path = self.root/'after.png'
        path.write_bytes(b'after')
        evidence = florr_actor.menu_evidence('ack', self.feedback, 'lobby', self.receipt)
        response = dict(self.response, diagnostics={}, raw='recorded model response')
        def record(i):
            team_vision.review_sample('florr', 'B', dict(task='ack'), response,
                                      str(i).encode(), path, self.receipt, evidence=evidence)
        record(0)
        first, = folder.glob('*/sample.json')
        native = json.loads(first.read_text())
        self.assertEqual(native['actor'], 'Lumine2')
        self.assertEqual(native['raw'], response['raw'])
        padding = first.with_name('padding')
        with padding.open('wb') as f:
            f.truncate(8*2**20)
        record(1)
        self.assertEqual(list(folder.glob('*/sample.json')), [first])
        padding.unlink()
        for i in range(1, 16):
            record(i)
        self.assertEqual(len(list(folder.glob('*/sample.json'))), 12)
        self.assertTrue(first.exists())
        self.assertFalse((folder.parent/'actor-progress').exists())

    @patch('team_vision.predict_button')
    @patch('team_runtime.infer')
    def test_abstention_and_rejection_preserve_native_fallback(self, infer, native):
        for proposal, why in [
            ({}, 'head_unavailable'),
            (dict(action=None), 'abstained'),
            (dict(action=dict(keys_33ms=[['RB']])), 'pointer_rejected'),
            (dict(action=dict(mouse=dict(dx=1))), 'no_click'),
            (dict(action=dict(keys_33ms=['LB'])), 'invalid_packet'),
        ]:
            if proposal:
                proposal['diagnostics'] = dict(buttonHead=226, reader='link29', reason='test')
            infer.return_value = proposal
            native.reset_mock()
            feedback = {}
            result = florr_actor.menu_step('B', 'full.png', ('确定', 20, 20, 60, 30),
                                           [40, 35], [100, 70], True, feedback)
            native.assert_called_once_with('B', 'full.png', '确定', retry=True)
            self.assertIs(result, native.return_value)
            self.assertEqual(feedback['fallbackReason'], why)
            if proposal:
                self.assertEqual(feedback['reader'], 'link29')
                self.assertEqual(feedback['readerReason'], 'test')

    @patch.dict(sys.modules, cv2=MagicMock())
    @patch('florr_actor.log')
    @patch('team_runtime.check_memory')
    @patch('florr_actor.menu_guard', return_value=True)
    @patch('florr_actor.named_control', return_value=('确定', 20, 20, 60, 30))
    @patch('florr_status.classify')
    @patch('team_runtime.infer')
    def test_two_turn_record_uses_ack_frame_and_fresh_lobby_only(self, infer, classify, *unused):
        sys.modules['cv2'].imread.return_value.shape = (70, 100, 3)
        frame = self.root/'frame.png'
        frame.with_suffix('.pointer.png').write_bytes(b'model view')
        frame.write_bytes(b'offline')
        infer.return_value = dict(self.response, diagnostics=dict(buttonHead=226, reader='glyph30'))
        classify.return_value = 'offline'
        move = Mock(return_value={'A': dict(sent=True, cursor=self.receipt['cursor'])})
        live = Mock(pending={}, pointers={'A': [40, 35]}, receipts={}, plans=1,
                    stats={'A': dict(calls=0, moves=0, attacks=0)}, feedback={})
        plan = dict(brief='确认', strategy='hold', roles={'A': dict(task='ack', text='确定')})
        report = florr_actor.turn(live, {'A': frame}, plan, lambda:{'A': frame}, move)
        self.assertEqual(report['menuFeedback']['A']['reader'], 'glyph30')
        self.assertIn('A', live.pending)
        self.assertEqual(list(self.root.rglob('sample.json')), [])
        classify.return_value = 'lobby'
        frame.write_bytes(b'lobby')
        plan['roles']['A'] = dict(task='wait', text='等待')
        florr_actor.turn(live, {'A': frame}, plan, lambda:{'A': frame}, move)
        move.assert_called_once()
        saved, = self.root.rglob('sample.json')
        self.assertEqual(saved.parent.parent.name, 'actor-reconnect')
        meta = json.loads(saved.read_text())
        self.assertEqual(meta['reader'], 'glyph30')
        self.assertEqual(meta['evidence']['kind'], 'transition')
        self.assertEqual(meta['evidence']['state'], 'lobby')
        self.assertEqual(saved.with_name('actor.png').read_bytes(), b'model view')
        self.assertEqual(saved.with_name('after.png').read_bytes(), b'lobby')
        self.assertFalse(live.pending)
